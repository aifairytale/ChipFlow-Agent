package modelmgr

import (
	"context"
	"crypto/cipher"
	"crypto/sha256"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/coze-dev/coze-studio/backend/api/model/admin/config"
	"github.com/coze-dev/coze-studio/backend/bizpkg/config/modelmgr/internal/model"
	"github.com/coze-dev/coze-studio/backend/bizpkg/config/modelmgr/internal/query"
	"golang.org/x/sync/singleflight"
	"gorm.io/gorm/clause"
)

//go:embed model-catalog.json
var catalogBytes []byte

type modelSpec struct {
	Context, Output             int64
	Vision, Tools, Audio, Video bool
}

var specs map[string]map[string]modelSpec

func init() {
	if err := json.Unmarshal(catalogBytes, &specs); err != nil {
		panic(err)
	}
}

func vendor(class, url string) string {
	if class == "GPT" {
		if name := compatible[strings.TrimRight(url, "/")]; name != "" {
			return name
		}
	}
	return map[string]string{"GPT": "openai", "DeekSeek": "deepseek", "QWen": "tongyi", "Claude": "anthropic", "Gemini": "gemini"}[class]
}

type ProviderChange struct {
	BaseURL, Action, Class, Endpoint, Key, Alias, Select, ID string
	Names                                                    []string
	Enabled, Auto                                            bool
}
type credential struct {
	Alias, Secret, BaseURL string
	Verified, Checked      int64
}

func (k credential) id() string { return credentialID(k.BaseURL + "\x00" + k.Secret) }
func credentialURL(class, endpoint, raw string) (string, error) {
	raw = strings.TrimRight(strings.TrimSpace(raw), "/")
	if raw == "" {
		if compatible[endpoint] != "" {
			return endpoint, nil
		}
		return "", nil
	}
	u, err := url.Parse(raw)
	if err != nil || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || len(raw) > 1024 || (u.Scheme != "https" && u.Scheme != "http") {
		return "", invalidProvider
	}
	return raw, nil
}

// Probes never keep database locks while contacting a supplier.
type Probe struct {
	Models []*Model
	KeyID  string
	Cached bool
}
type probeResult struct {
	keyID  string
	passed bool
}

var providerChecks singleflight.Group

func (k credential) nextCheck() int64 {
	if k.Verified > 0 {
		return k.Verified + int64(12*time.Hour/time.Second)
	}
	if k.Checked > 0 {
		return k.Checked + int64(5*time.Minute/time.Second)
	}
	return 0
}

func (c *ModelConfig) Providers(ctx context.Context, r ProviderChange, vault cipher.AEAD, verify func(*Model) error) ([]providerView, error) {
	if r.Action != "models" && r.Action != "test" {
		return c.providerTxn(ctx, r, vault, nil, nil)
	}
	if len(r.Names) == 0 || len(r.Names) > 5 {
		return nil, invalidProvider
	}
	if r.Action == "models" {
		return c.checkProvider(ctx, r, vault, verify)
	}
	// Concurrent panels and tabs share the same check. The id covers both key and URL.
	if len(r.Names) != 1 {
		return nil, invalidProvider
	}
	token, _ := json.Marshal([]string{r.Class, r.Endpoint, r.Select, r.Names[0], strconv.FormatBool(r.Auto)})
	value, err, _ := providerChecks.Do(string(token), func() (any, error) { return c.checkProvider(ctx, r, vault, verify) })
	if err != nil {
		return nil, err
	}
	return value.([]providerView), nil
}

func (c *ModelConfig) checkProvider(ctx context.Context, r ProviderChange, vault cipher.AEAD, verify func(*Model) error) ([]providerView, error) {
	var check Probe
	if _, err := c.providerTxn(ctx, r, vault, &check, nil); err != nil {
		return nil, err
	}
	if check.Cached {
		return []providerView{}, nil
	}
	result := &probeResult{keyID: check.KeyID, passed: true}
	for _, m := range check.Models {
		if err := verify(m); err != nil {
			if r.Action == "test" {
				result.passed = false
				if _, e := c.providerTxn(ctx, r, vault, nil, result); e != nil {
					return nil, e
				}
			}
			return nil, fmt.Errorf("模型 %s 通信失败，请检查模型 ID、密钥、地址和访问权限", m.Connection.BaseConnInfo.Model)
		}
	}
	return c.providerTxn(ctx, r, vault, nil, result)
}

type providerState struct {
	Group    *string
	Disabled bool
	Pool     []byte
	// A soft-deleted last model can hold the encrypted supplier pool until
	// another model is added. Never expose this row as a callable model.
	RetainedKey string `json:",omitempty"`
}
type providerView struct {
	Current               string
	URLs                  map[string]string
	Verified, NextCheck   map[string]int64
	Class, Endpoint, Icon string
	Keys                  map[string]string
	Models                []map[string]any
	Updated               int64
}

var providerLock sync.Mutex
var invalidProvider = errors.New("供应商配置无效，请刷新后重试")
var endpointChanged = errors.New("更换服务器或协议时，请重新输入 API Key")
var duplicateKey = errors.New("该地址和密钥已存在，请选择已有密钥")

func rowKey(m *model.ModelInstance) string {
	b := m.Connection.BaseConnInfo
	return (credential{Secret: b.APIKey, BaseURL: b.BaseURL}).id()
}

func editCredential(r ProviderChange, old credential, pool map[string]credential) (credential, error) {
	old.Alias = strings.TrimSpace(r.Alias)
	if old.Alias == "" || len(old.Alias) > 64 {
		return credential{}, invalidProvider
	}
	if r.Action == "rename" {
		return old, nil
	}
	base, err := credentialURL(r.Class, r.Endpoint, r.BaseURL)
	if err != nil {
		return credential{}, err
	}
	secret := strings.TrimSpace(r.Key)
	if len(secret) > 4096 {
		return credential{}, invalidProvider
	}
	if secret == "" {
		if old.Secret != "" && base != old.BaseURL {
			a, e1 := url.Parse(old.BaseURL)
			b, e2 := url.Parse(base)
			if e1 != nil || e2 != nil || a.Host == "" || !strings.EqualFold(a.Host, b.Host) || a.Scheme != b.Scheme {
				return credential{}, endpointChanged
			}
		}
		secret = old.Secret
	}
	if secret == "" && r.Class != "Llama" {
		return credential{}, invalidProvider
	}
	if secret == old.Secret && base == old.BaseURL {
		return old, nil
	}
	next := credential{Alias: old.Alias, Secret: secret, BaseURL: base}
	if _, found := pool[next.id()]; found {
		return credential{}, duplicateKey
	}
	return next, nil
}

func retainedKey(m *model.ModelInstance) string {
	var ext struct{ Provider providerState }
	if m.DeletedAt.Valid && json.Unmarshal([]byte(m.Extra), &ext) == nil {
		return ext.Provider.RetainedKey
	}
	return ""
}

// Deletion revokes the model immediately, also for old workflow references
// resolved via Unscoped. The API key must not remain on a deleted connection.
func removeProviderModel(ctx context.Context, tx *query.Query, m *model.ModelInstance, group string, sealed []byte) error {
	state := providerState{Disabled: true, Group: &group}
	if len(sealed) > 0 {
		state.Pool = sealed
		state.RetainedKey = rowKey(m)
	}
	raw, err := json.Marshal(map[string]any{"Provider": state})
	if err != nil {
		return err
	}
	m.Extra = string(raw)
	m.Connection.BaseConnInfo.APIKey = ""
	q := tx.ModelInstance.WithContext(ctx)
	if err = q.Save(m); err != nil {
		return err
	}
	info, err := q.Where(tx.ModelInstance.ID.Eq(m.ID)).Delete()
	if err != nil {
		return err
	}
	if info.RowsAffected != 1 {
		return invalidProvider
	}
	return nil
}

func providerDisabled(row *model.ModelInstance) bool {
	var ext struct{ Provider providerState }
	json.Unmarshal([]byte(row.Extra), &ext)
	return ext.Provider.Disabled
}
func credentialID(key string) string { return fmt.Sprintf("%x", sha256.Sum256([]byte(key)))[:20] }
func (c *ModelConfig) providerTxn(ctx context.Context, r ProviderChange, vault cipher.AEAD, probe *Probe, result *probeResult) ([]providerView, error) {
	providerLock.Lock()
	defer providerLock.Unlock()
	var out []providerView
	err := query.Q.Transaction(func(tx *query.Query) error {
		q := tx.ModelInstance.WithContext(ctx)
		rows, err := q.Unscoped().Where(tx.ModelInstance.DeletedAt.IsNull()).Or(tx.ModelInstance.Extra.Like("%\"RetainedKey\"%")).Clauses(clause.Locking{Strength: "UPDATE"}).Find()
		if err != nil {
			return err
		}
		for _, p := range getModelProviderList() {
			class := p.ModelClass.String()
			endpoints := map[string][]*model.ModelInstance{}
			for _, m := range rows {
				if m.DeletedAt.Valid && retainedKey(m) == "" {
					continue
				}
				if m.Provider != nil && m.Provider.ModelClass == p.ModelClass && m.Connection != nil && m.Connection.BaseConnInfo != nil {
					url := providerGroup(m)
					endpoints[url] = append(endpoints[url], m)
				}
			}
			if class == "GPT" {
				hasOpenAI := false
				for url := range endpoints {
					if vendor(class, url) == "openai" {
						hasOpenAI = true
					}
				}
				if !hasOpenAI {
					endpoints[""] = nil
				}
				for url := range compatible {
					if _, ok := endpoints[url]; !ok {
						if _, ok = endpoints[url+"/"]; !ok {
							endpoints[url] = nil
						}
					}
				}
			}
			if len(endpoints) == 0 {
				endpoints[""] = nil
			}
			for url, group := range endpoints {
				aad := []byte("provider:" + class + ":" + url)
				pool := map[string]credential{}
				view := providerView{URLs: map[string]string{}, Verified: map[string]int64{}, NextCheck: map[string]int64{}, Class: class, Endpoint: url, Icon: p.IconURL, Keys: map[string]string{}, Models: []map[string]any{}}
				if p.IconURI != "" {
					view.Icon, _ = c.oss.GetObjectUrl(ctx, p.IconURI)
				}
				names := map[string]bool{}
				var holder *model.ModelInstance
				live := make([]*model.ModelInstance, 0, len(group))
				for _, m := range group {
					b := m.Connection.BaseConnInfo
					var ext struct{ Provider providerState }
					if m.Extra != "" && json.Unmarshal([]byte(m.Extra), &ext) != nil {
						return invalidProvider
					}
					if len(ext.Provider.Pool) > 0 {
						var stored map[string]credential
						data, e := vault.Open(nil, nil, ext.Provider.Pool, aad)
						if e != nil || json.Unmarshal(data, &stored) != nil {
							return invalidProvider
						}
						for old, k := range stored {
							if old == credentialID(k.Secret) {
								k.BaseURL = url
							}
							pool[k.id()] = k
						}
					}
					if m.DeletedAt.Valid {
						holder = m
						continue
					}
					live = append(live, m)
					names[b.Model] = true
					id := rowKey(m)
					if _, ok := pool[id]; !ok {
						pool[id] = credential{Alias: "默认密钥", Secret: b.APIKey, BaseURL: b.BaseURL}
					}
					view.Models = append(view.Models, map[string]any{"id": strconv.FormatInt(m.ID, 10), "name": m.DisplayInfo.Name, "model": b.Model, "enabled": !ext.Provider.Disabled, "key": id})
					if m.UpdatedAt > view.Updated {
						view.Updated = m.UpdatedAt
					}
				}
				group = live
				if len(group) > 0 {
					view.Current = rowKey(group[0])
				} else if holder != nil {
					view.Current = retainedKey(holder)
					view.Updated = holder.UpdatedAt
				}
				for id, k := range pool {
					suffix := ""
					if len(k.Secret) > 6 {
						suffix = " · ••••" + k.Secret[len(k.Secret)-4:]
					}
					view.URLs[id] = k.BaseURL
					view.Verified[id] = k.Verified
					view.NextCheck[id] = k.nextCheck()
					view.Keys[id] = k.Alias + suffix
				}
				if view.Updated > 0 {
					view.Updated /= 1000
				}
				out = append(out, view)
				if r.Action == "list" || r.Class != class || r.Endpoint != url {
					continue
				}
				// Retire the temporary pool in the same transaction as model creation.
				updateHolder := func(current string, sealed []byte) error {
					if holder == nil {
						return nil
					}
					state := providerState{Disabled: true, Group: &url, RetainedKey: current, Pool: sealed}
					raw, err := json.Marshal(map[string]any{"Provider": state})
					if err != nil {
						return err
					}
					_, err = q.Unscoped().Where(tx.ModelInstance.ID.Eq(holder.ID)).UpdateColumn(tx.ModelInstance.Extra, string(raw))
					return err
				}
				switch r.Action {
				case "delete_model":
					for _, m := range group {
						if strconv.FormatInt(m.ID, 10) != r.ID {
							continue
						}
						raw, err := json.Marshal(pool)
						if err != nil {
							return err
						}
						sealed := vault.Seal(nil, nil, raw, aad)
						if err = updateHolder("", nil); err != nil {
							return err
						}
						if len(group) > 1 {
							// Imported rows can predate the shared credential pool.
							for _, other := range group {
								if other.ID == m.ID {
									continue
								}
								if err = updateProviderState(other, nil, sealed, url); err != nil {
									return err
								}
								if _, err = q.Where(tx.ModelInstance.ID.Eq(other.ID)).UpdateColumn(tx.ModelInstance.Extra, other.Extra); err != nil {
									return err
								}
							}
							sealed = nil
						}
						return removeProviderModel(ctx, tx, m, url, sealed)
					}
					return invalidProvider
				case "toggle":
					for _, m := range group {
						if strconv.FormatInt(m.ID, 10) == r.ID {
							return saveProviderRow(ctx, tx, m, &r.Enabled, nil)
						}
					}
					return invalidProvider
				case "add", "switch", "models", "test", "rename", "edit", "remove":
				default:
					return invalidProvider
				}
				if r.Action != "test" && r.Action != "models" && (r.Action != "add" || len(pool) > 0) {
					r.Names = nil
				}
				if r.Action == "rename" || r.Action == "edit" || r.Action == "remove" {
					k, ok := pool[r.Select]
					if !ok {
						return invalidProvider
					}
					current := view.Current
					if r.Action != "remove" {
						next, e := editCredential(r, k, pool)
						if e != nil {
							return e
						}
						delete(pool, r.Select)
						pool[next.id()] = next
						if current == r.Select {
							current = next.id()
						}
						for _, m := range group {
							if rowKey(m) == r.Select {
								m.Connection.BaseConnInfo.APIKey = next.Secret
								m.Connection.BaseConnInfo.BaseURL = next.BaseURL
							}
						}
					} else {
						for _, m := range group {
							if (credential{Secret: m.Connection.BaseConnInfo.APIKey, BaseURL: m.Connection.BaseConnInfo.BaseURL}).id() == r.Select {
								return invalidProvider
							}
						}
						delete(pool, r.Select)
						if current == r.Select {
							current = ""
							for id := range pool {
								current = id
								break
							}
						}
					}
					raw, _ := json.Marshal(pool)
					sealed := vault.Seal(nil, nil, raw, aad)
					for _, m := range group {
						if e := saveProviderRow(ctx, tx, m, nil, sealed, url); e != nil {
							return e
						}
					}
					if len(group) == 0 && current != "" {
						return updateHolder(current, sealed)
					}
					return updateHolder("", nil)
				}
				if r.Action == "add" {
					r.Key = strings.TrimSpace(r.Key)
					if (r.Key == "" && class != "Llama") || len(r.Key) > 4096 || len(r.Alias) > 64 || len(pool) >= 20 {
						return invalidProvider
					}
					if r.Alias == "" {
						r.Alias = fmt.Sprintf("API Key %d", len(pool)+1)
					}
					base, e := credentialURL(class, url, r.BaseURL)
					if e != nil {
						return e
					}
					add := credential{Alias: r.Alias, Secret: r.Key, BaseURL: base}
					r.Select = add.id()
					if _, exists := pool[r.Select]; exists {
						return invalidProvider
					}
					pool[r.Select] = add
				}
				key, ok := pool[r.Select]
				if !ok || len(r.Names) > 32 {
					return invalidProvider
				}
				if probe != nil {
					probe.KeyID = key.id()
					if r.Action == "test" && r.Auto && key.nextCheck() > time.Now().Unix() {
						probe.Cached = true
						return nil
					}
					for _, requested := range r.Names {
						name := strings.TrimSpace(requested)
						if name == "" || len(name) > 128 || strings.ContainsAny(name, "\n\r\t ") || r.Action == "test" && !names[name] {
							return invalidProvider
						}
						meta, e := modelMetaConf.GetModelMeta(p.ModelClass, name)
						if e != nil {
							return e
						}
						conn := meta.Connection
						if conn == nil {
							conn = &config.Connection{}
						}
						conn.BaseConnInfo = &config.BaseConnectionInfo{Model: name, BaseURL: key.BaseURL, APIKey: key.Secret}
						probe.Models = append(probe.Models, &Model{Model: &config.Model{Provider: p, Connection: conn, DisplayInfo: meta.DisplayInfo, Capability: meta.Capability, Parameters: meta.Parameters}})
					}
					return nil
				}
				if r.Action == "models" || r.Action == "test" {
					if result == nil || result.keyID != key.id() {
						return invalidProvider
					}
					key.Checked = time.Now().Unix()
					key.Verified = 0
					if result.passed {
						key.Verified = key.Checked
					}
					pool[r.Select] = key
					if r.Action == "test" {
						// Auto-checks update only credential health, not model configuration or edit times.
						raw, _ := json.Marshal(pool)
						sealed := vault.Seal(nil, nil, raw, aad)
						for _, m := range group {
							if err := updateProviderState(m, nil, sealed, url); err != nil {
								return err
							}
							if _, err := q.Where(tx.ModelInstance.ID.Eq(m.ID)).UpdateColumn(tx.ModelInstance.Extra, m.Extra); err != nil {
								return err
							}
						}
						return nil
					}
				}
				if len(group) == 0 && holder == nil && len(r.Names) == 0 {
					return invalidProvider
				}
				raw, _ := json.Marshal(pool)
				sealed := vault.Seal(nil, nil, raw, aad)
				if holder != nil {
					if len(group) == 0 && len(r.Names) == 0 {
						current := view.Current
						if r.Action == "switch" {
							current = r.Select
						}
						return updateHolder(current, sealed)
					}
					if err := updateHolder("", nil); err != nil {
						return err
					}
				}
				for _, m := range group {
					if r.Action == "switch" || len(pool) == 1 {
						m.Connection.BaseConnInfo.APIKey = key.Secret
						m.Connection.BaseConnInfo.BaseURL = key.BaseURL
					}
					if err := saveProviderRow(ctx, tx, m, nil, sealed, url); err != nil {
						return err
					}
				}
				for _, name := range r.Names {
					name = strings.TrimSpace(name)
					if name == "" || len(name) > 128 || strings.ContainsAny(name, "\n\r\t ") {
						return invalidProvider
					}
					if names[name] {
						continue
					}
					names[name] = true
					meta, e := modelMetaConf.GetModelMeta(p.ModelClass, name)
					if e != nil {
						return e
					}
					conn := meta.Connection
					if conn == nil {
						conn = &config.Connection{}
					}
					conn.BaseConnInfo = &config.BaseConnectionInfo{Model: name, APIKey: key.Secret, BaseURL: key.BaseURL}
					meta.DisplayInfo.Name = name
					if spec, ok := specs[vendor(class, url)][name]; ok {
						meta.DisplayInfo.MaxTokens = spec.Context
						if spec.Output > 0 {
							meta.DisplayInfo.OutputTokens = spec.Output
						}
						if meta.Capability != nil {
							multi := spec.Vision || spec.Audio || spec.Video
							meta.Capability.ImageUnderstanding = &spec.Vision
							meta.Capability.SupportMultiModal = &multi
							meta.Capability.VideoUnderstanding = &spec.Video
							meta.Capability.AudioUnderstanding = &spec.Audio
							meta.Capability.FunctionCall = &spec.Tools
						}
					}
					extra, _ := json.Marshal(map[string]any{"Provider": providerState{Pool: sealed, Group: &url}})
					m := &model.ModelInstance{Type: int32(config.ModelType_LLM), Provider: p, DisplayInfo: meta.DisplayInfo, Connection: conn, Capability: meta.Capability, Parameters: meta.Parameters, Extra: string(extra)}
					if e = q.Create(m); e != nil {
						return e
					}
				}
				return nil
			}
		}
		if r.Action != "list" {
			return invalidProvider
		}
		return nil
	})
	if err == endpointChanged || err == duplicateKey {
		return nil, err
	}
	if err != nil {
		return nil, invalidProvider
	}
	if r.Action == "add" {
		if err := c.SetDoNotUseOldModelConf(ctx); err != nil {
			return nil, err
		}
	}
	return out, nil
}
func saveProviderRow(ctx context.Context, tx *query.Query, m *model.ModelInstance, enabled *bool, pool []byte, groups ...string) error {
	if err := updateProviderState(m, enabled, pool, groups...); err != nil {
		return err
	}
	return tx.ModelInstance.WithContext(ctx).Save(m)
}

func updateProviderState(m *model.ModelInstance, enabled *bool, pool []byte, groups ...string) error {
	ext := map[string]json.RawMessage{}
	if m.Extra != "" {
		if err := json.Unmarshal([]byte(m.Extra), &ext); err != nil || ext == nil {
			return invalidProvider
		}
	}
	var state providerState
	if v := ext["Provider"]; len(v) > 0 {
		if err := json.Unmarshal(v, &state); err != nil {
			return err
		}
	}
	if enabled != nil {
		state.Disabled = !*enabled
	}
	if pool != nil {
		state.Pool = pool
		state.Group = &groups[0]
	}
	ext["Provider"], _ = json.Marshal(state)
	data, _ := json.Marshal(ext)
	m.Extra = string(data)
	return nil
}
