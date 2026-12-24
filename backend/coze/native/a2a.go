package externalagents

import (
	"bytes"
	"context"
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"image/png"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"
)

type Asset struct {
	Runtime     string        `json:"runtime,omitempty"`
	LocalSkills bool          `json:"local_skills,omitempty"`
	Options     *Capabilities `json:"options,omitempty"`
	Icon        string        `json:"icon,omitempty"`
	EditTime    int64         `json:"edit_time"`
	ID          string        `json:"id"`
	Name        string        `json:"name"`
	Endpoint    string        `json:"endpoint"`
	Description string        `json:"description"`
	Auth        bool          `json:"auth"`
}
type Record struct {
	Asset
	Token string `json:"token"`
}

var mu sync.Mutex
var validID = regexp.MustCompile("^[a-f0-9]{32}$")

func ID() string { var b [16]byte; rand.Read(b[:]); return hex.EncodeToString(b[:]) }
func directory(uid, space int64) string {
	return filepath.Join(os.Getenv("CHIPFLOW_AGENT_DIR"), fmt.Sprintf("%d-%d", uid, space))
}
func Load(uid, space int64, id string) (Record, error) {
	var r Record
	if uid > 0 && space > 0 && validID.MatchString(id) && os.Getenv("CHIPFLOW_AGENT_DIR") != "" {
		b, e := os.ReadFile(filepath.Join(directory(uid, space), id+".sealed"))
		if e == nil {
			box, e := vault()
			if e != nil {
				return r, e
			}
			b, e = box.Open(nil, nil, b, []byte(fmt.Sprintf("%d/%d/%s", uid, space, id)))
			if e == nil && json.Unmarshal(b, &r) == nil && r.ID == id {
				if r.Name == "Codex" && strings.HasSuffix(r.Endpoint, ":19094") && r.Description == "当前 Windows 账号的 Codex CLI · 只读独立任务" {
					r.Description = "当前 Windows 账号的 Codex CLI · 使用已绑定的平台技能"
				}
				return r, nil
			}
		}
	}
	return Record{}, errors.New("未找到当前用户和空间的外部 Agent，请重新绑定")
}
func Manage(ctx context.Context, uid, space int64, op string, r Record) (any, error) {
	if uid <= 0 || space <= 0 || os.Getenv("CHIPFLOW_AGENT_DIR") == "" {
		return nil, errors.New("资源存储未配置")
	}
	dir := directory(uid, space)
	switch op {
	case "list":
		entries, e := os.ReadDir(dir)
		if e != nil && !os.IsNotExist(e) {
			return nil, e
		}
		list := []Asset{}
		for _, f := range entries {
			if strings.HasSuffix(f.Name(), ".sealed") {
				a, e := Load(uid, space, strings.TrimSuffix(f.Name(), ".sealed"))
				if e != nil {
					return nil, e
				}
				if a.EditTime == 0 {
					info, err := f.Info()
					if err != nil {
						return nil, err
					}
					a.EditTime = info.ModTime().Unix()
				}
				list = append(list, a.Asset)
			}
		}
		return list, nil
	case "delete", "test", "capabilities":
		a, e := Load(uid, space, r.ID)
		if e != nil {
			return nil, e
		}
		if op == "capabilities" {
			asset, err := verify(ctx, a)
			if err != nil {
				return nil, err
			}
			if asset.Options == nil {
				return Capabilities{}, nil
			}
			return asset.Options, nil
		}
		if op == "test" {
			return verify(ctx, a)
		}
		mu.Lock()
		defer mu.Unlock()
		diskMu.Lock()
		defer diskMu.Unlock()
		if e = os.Remove(filepath.Join(dir, a.ID+".sealed")); e != nil {
			return nil, e
		}
		return nil, os.RemoveAll((SessionScope{Owner: uid, Space: space, Agent: a.ID}).folder())
	case "icon":
		if err := validateIcon(r.Icon); err != nil {
			return nil, err
		}
		mu.Lock()
		defer mu.Unlock()
		stored, err := Load(uid, space, r.ID)
		if err != nil {
			return nil, err
		}
		stored.Icon = r.Icon
		stored.EditTime = time.Now().Unix()
		return save(uid, space, stored)
	case "create", "verify":
		if err := validateIcon(r.Icon); err != nil {
			return nil, err
		}
		r.Name = strings.TrimSpace(r.Name)
		r.Endpoint = strings.TrimRight(strings.TrimSpace(r.Endpoint), "/")
		if len(r.Name) > 120 || len(r.Token) > 4096 || len(r.Endpoint) > 2048 {
			return nil, errors.New("输入过长")
		}
		a, e := verify(ctx, r)
		if e != nil {
			return nil, e
		}
		if op == "verify" {
			return a, nil
		}
		a.Options = nil
		a.ID = ID()
		a.Icon = r.Icon
		a.EditTime = time.Now().Unix()
		r.Asset = a
		mu.Lock()
		defer mu.Unlock()
		return save(uid, space, r)
	}
	return nil, errors.New("未知操作")
}

func validateIcon(icon string) error {
	if icon == "" {
		return nil
	}
	const prefix = "data:image/png;base64,"
	invalid := errors.New("请上传不超过 128 × 128 的 PNG 图标")
	if !strings.HasPrefix(icon, prefix) || len(icon) > 128*1024 {
		return invalid
	}
	raw, e := base64.StdEncoding.DecodeString(strings.TrimPrefix(icon, prefix))
	if e != nil {
		return invalid
	}
	cfg, e := png.DecodeConfig(bytes.NewReader(raw))
	if e != nil || cfg.Width > 128 || cfg.Height > 128 {
		return invalid
	}
	if _, e = png.Decode(bytes.NewReader(raw)); e != nil {
		return invalid
	}
	return nil
}

func save(uid, space int64, r Record) (any, error) {
	dir := directory(uid, space)
	a := r.Asset
	var e error
	if e = os.MkdirAll(dir, 0700); e != nil {
		return nil, e
	}
	b, e := json.Marshal(r)
	if e != nil {
		return nil, e
	}
	box, e := vault()
	if e != nil {
		return nil, e
	}
	b = box.Seal(nil, nil, b, []byte(fmt.Sprintf("%d/%d/%s", uid, space, a.ID)))
	tmp, e := os.CreateTemp(dir, ".new-")
	if e != nil {
		return nil, e
	}
	defer os.Remove(tmp.Name())
	_, e = tmp.Write(b)
	ce := tmp.Close()
	if e != nil {
		return nil, e
	}
	if ce != nil {
		return nil, ce
	}
	return a, os.Rename(tmp.Name(), filepath.Join(dir, a.ID+".sealed"))
}

// Only an operator-approved origin may receive a request or credential.
func (r Record) request(ctx context.Context, path string, body any, out any) error {
	u, e := url.Parse(r.Endpoint)
	if e != nil || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || u.Opaque != "" || u.Scheme != "https" && u.Scheme != "http" {
		return errors.New("请填写 A2A 服务根地址")
	}
	origin := u.Scheme + "://" + u.Host
	trusted := false
	for _, v := range strings.Split(os.Getenv("CHIPFLOW_A2A_ORIGINS"), ",") {
		if strings.TrimSpace(v) == origin {
			trusted = true
		}
	}
	if !trusted && u.Scheme != "https" {
		return errors.New("内网或 HTTP 服务需配置 CHIPFLOW_A2A_ORIGINS")
	}
	tr := &http.Transport{DisableKeepAlives: true, DialContext: func(c context.Context, network, addr string) (net.Conn, error) {
		host, port, e := net.SplitHostPort(addr)
		if e != nil {
			return nil, e
		}
		ips, e := net.DefaultResolver.LookupIPAddr(c, host)
		if e != nil {
			return nil, e
		}
		for _, ip := range ips {
			if !trusted && (!ip.IP.IsGlobalUnicast() || ip.IP.IsPrivate() || strings.HasPrefix(ip.IP.String(), "100.100.100.") || ip.IP.To4() == nil) {
				continue
			}
			return (&net.Dialer{}).DialContext(c, network, net.JoinHostPort(ip.IP.String(), port))
		}
		return nil, errors.New("地址不可用")
	}}
	client := http.Client{Transport: tr, Timeout: 30 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	method := "GET"
	var reader io.Reader
	if body != nil {
		method = "POST"
		b, e := json.Marshal(body)
		if e != nil {
			return e
		}
		reader = strings.NewReader(string(b))
	}
	req, e := http.NewRequestWithContext(ctx, method, r.Endpoint+path, reader)
	if e != nil {
		return errors.New("地址无效")
	}
	req.Header.Set("A2A-Version", "1.0")
	req.Header.Set("Accept", "application/a2a+json, application/json")
	if body != nil {
		req.Header.Set("Content-Type", "application/a2a+json")
		if payload, ok := body.(map[string]any); ok {
			if msg, ok := payload["message"].(map[string]any); ok && msg["extensions"] != nil {
				extensions, _ := msg["extensions"].([]string)
				req.Header.Set("A2A-Extensions", strings.Join(extensions, ", "))
			}
		}
	}
	if r.Token != "" {
		req.Header.Set("Authorization", "Bearer "+r.Token)
	}
	res, e := client.Do(req)
	if e != nil {
		return errors.New("A2A 连接失败，请检查地址、网络及访问权限")
	}
	defer res.Body.Close()
	if res.StatusCode/100 != 2 {
		return fmt.Errorf("A2A HTTP %d", res.StatusCode)
	}
	b, e := io.ReadAll(io.LimitReader(res.Body, 4<<20+1))
	if e != nil || len(b) > 4<<20 || json.Unmarshal(b, out) != nil {
		return errors.New("A2A 响应无效或超过 4 MiB")
	}
	return nil
}
func verify(ctx context.Context, r Record) (Asset, error) {
	var card struct {
		Name, Description   string
		SupportedInterfaces []struct{ ProtocolBinding, ProtocolVersion, URL string }
		Capabilities        struct {
			Extensions []struct {
				URI    string
				Params json.RawMessage
			}
		}
	}
	if e := r.request(ctx, "/.well-known/agent-card.json", nil, &card); e != nil {
		return Asset{}, e
	}
	for _, i := range card.SupportedInterfaces {
		if i.ProtocolBinding == "HTTP+JSON" && i.ProtocolVersion == "1.0" && strings.TrimRight(i.URL, "/") == r.Endpoint && strings.TrimSpace(card.Name) != "" {
			if r.Name == "" {
				r.Name = card.Name
			}
			result := Asset{Name: r.Name, Description: card.Description, Endpoint: r.Endpoint, Auth: r.Token != ""}
			for _, ext := range card.Capabilities.Extensions {
				if ext.URI == LocalSkillsURI {
					result.LocalSkills = true
				}
				var opts Capabilities
				if ext.URI == OptionsURI && json.Unmarshal(ext.Params, &opts) == nil {
					result.Options = opts.clean()
				}
			}
			if result.LocalSkills && result.Options != nil && len(result.Options.Profiles) > 0 {
				var marker struct{ Origin string }
				raw, err := os.ReadFile(filepath.Join(os.Getenv("CHIPFLOW_AGENT_DIR"), ".dsh-local.json"))
				if err == nil && json.Unmarshal(raw, &marker) == nil && marker.Origin == r.Endpoint {
					result.Runtime = "dsh"
				}
			}
			return result, nil
		}
	}
	return Asset{}, errors.New("Agent Card 需声明与填写地址一致的 A2A 1.0 HTTP+JSON 接口")
}

type Part struct{ Text string }
type Message struct{ Parts []Part }
type Task struct {
	ID     string
	Status struct {
		State   string
		Message Message
	}
	Artifacts []Message
}

var taskID = regexp.MustCompile("^[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,255}$")

func Run(ctx context.Context, r Record, prompt string, images ...string) (map[string]any, error) {
	return RunWithOptions(ctx, r, ModelOptions{}, prompt, images...)
}
func RunWithOptions(ctx context.Context, r Record, opt ModelOptions, prompt string, images ...string) (map[string]any, error) {
	return RunWithJob(ctx, r, opt, nil, prompt, images...)
}
func RunWithJob(ctx context.Context, r Record, opt ModelOptions, job *DesktopJob, prompt string, images ...string) (map[string]any, error) {
	if strings.TrimSpace(prompt) == "" {
		return nil, errors.New("请提供 task 任务文本")
	}
	var response struct {
		Message *Message
		Task    *Task
	}
	parts := []map[string]string{{"text": prompt}}
	if len(images) > 6 {
		return nil, errors.New("最多支持 6 张图片")
	}
	for i, src := range images {
		part, err := ImagePart(ctx, src)
		if err != nil {
			return nil, fmt.Errorf("图片 %d: %w", i+1, err)
		}
		parts = append(parts, part)
	}
	msg := map[string]any{"messageId": ID(), "role": "ROLE_USER", "parts": parts}
	if opt != (ModelOptions{}) {
		if err := opt.Check(ctx, r); err != nil {
			return nil, err
		}
	}
	var extensions []string
	meta := map[string]any{}
	if opt != (ModelOptions{}) {
		extensions = append(extensions, OptionsURI)
		meta[OptionsURI] = opt
	}
	if job != nil {
		id, cleanup, err := job.ticket()
		if err != nil {
			return nil, err
		}
		defer cleanup()
		extensions = append(extensions, LocalSkillsURI)
		meta[LocalSkillsURI] = map[string]string{"ticket": id}
	}
	if len(extensions) > 0 {
		msg["extensions"] = extensions
		msg["metadata"] = meta
	}
	payload := map[string]any{"message": msg, "configuration": map[string]any{"returnImmediately": true}}
	if e := r.request(ctx, "/message:send", payload, &response); e != nil {
		return nil, fmt.Errorf("任务提交结果未确认，请勿自动重发: %w", e)
	}
	var messages []Message
	id := ""
	if response.Message != nil {
		messages = []Message{*response.Message}
	} else if t := response.Task; t != nil && taskID.MatchString(t.ID) {
		id = t.ID
		for {
			switch t.Status.State {
			case "TASK_STATE_COMPLETED":
				messages = t.Artifacts
				if len(messages) == 0 {
					messages = []Message{t.Status.Message}
				}
			case "TASK_STATE_SUBMITTED", "TASK_STATE_WORKING":
				select {
				case <-ctx.Done():
					c, cancel := context.WithTimeout(context.Background(), 4*time.Second)
					defer cancel()
					var result Task
					if e := r.request(c, "/tasks/"+id+":cancel", struct{}{}, &result); e != nil || result.Status.State != "TASK_STATE_CANCELED" {
						return nil, fmt.Errorf("已停止等待，远端任务 %s 取消未确认", id)
					}
					return nil, ctx.Err()
				case <-time.After(time.Second):
				}
				next := new(Task)
				if e := r.request(ctx, "/tasks/"+id, nil, next); e != nil {
					return nil, fmt.Errorf("任务 %s 查询失败: %w", id, e)
				}
				if next.ID != id {
					return nil, errors.New("任务 ID 不一致")
				}
				t = next
				continue
			default:
				return nil, fmt.Errorf("A2A 任务 %s 状态 %s", id, t.Status.State)
			}
			break
		}
	} else {
		return nil, errors.New("缺少 A2A Message 或有效 Task")
	}
	var texts []string
	for _, m := range messages {
		for _, p := range m.Parts {
			if p.Text != "" {
				texts = append(texts, p.Text)
			}
		}
	}
	if len(texts) == 0 {
		return nil, errors.New("Agent 未返回文本结果")
	}
	return map[string]any{"text": strings.Join(texts, "\n"), "task_id": id, "status": "completed"}, nil
}
func vault() (cipher.AEAD, error) {
	key, e := os.ReadFile(os.Getenv("CHIPFLOW_AGENT_KEY_FILE"))
	if e != nil || len(key) != 32 {
		return nil, errors.New("Agent 存储密钥不可用")
	}
	block, e := aes.NewCipher(key)
	if e != nil {
		return nil, e
	}
	return cipher.NewGCMWithRandomNonce(block)
}

// Do not forward agent credentials or follow redirects when loading a workflow image.
func ImagePart(ctx context.Context, src string) (map[string]string, error) {
	const limit = 5 << 20
	var data []byte
	var err error
	if strings.HasPrefix(src, "data:image/") {
		header, b, ok := strings.Cut(src, ",")
		if !ok || !strings.HasSuffix(header, ";base64") || len(b) > base64.StdEncoding.EncodedLen(limit) {
			return nil, errors.New("图片数据无效或超过 5 MB")
		}
		data, err = base64.StdEncoding.DecodeString(b)
	} else {
		u, e := url.Parse(src)
		if e != nil || u.User != nil || u.Hostname() == "" {
			return nil, errors.New("图片 URL 无效")
		}
		local := false
		if os.Getenv("MINIO_ENDPOINT") == "minio:9000" && u.Query().Get("X-Amz-Signature") != "" {
			path := strings.TrimPrefix(u.Path, "/local_storage")
			if strings.HasPrefix(path, "/opencoze/") && !strings.Contains(path, "..") && (u.Host == "minio:9000" || strings.HasPrefix(u.Path, "/local_storage/")) {
				q := u.Query()
				q.Del("x-wf-file_name")
				u = &url.URL{Scheme: "http", Host: "minio:9000", Path: path, RawQuery: q.Encode()}
				src = u.String()
				local = true
			}
		}
		if !local && (u.Scheme != "https" || u.Port() != "" && u.Port() != "443") {
			return nil, errors.New("请使用公网 HTTPS 图片或图片 data URI")
		}
		dial := net.Dialer{}
		tr := &http.Transport{DisableKeepAlives: true, DialContext: func(ctx context.Context, network, addr string) (net.Conn, error) {
			if local && addr == "minio:9000" {
				return dial.DialContext(ctx, "tcp", addr)
			}
			host, port, e := net.SplitHostPort(addr)
			if e != nil {
				return nil, e
			}
			ips, e := net.DefaultResolver.LookupNetIP(ctx, "ip", host)
			if e != nil {
				return nil, e
			}
			for _, ip := range ips {
				ip = ip.Unmap()
				if !ip.IsGlobalUnicast() || ip.IsPrivate() || ip.IsLoopback() || ip.IsLinkLocalUnicast() || !ip.Is4() {
					continue
				}
				b := ip.As4()
				if b[0] == 0 || b[0] == 100 && b[1] >= 64 && b[1] <= 127 || b[0] == 198 && (b[1] == 18 || b[1] == 19) || b[0] >= 224 {
					continue
				}
				return dial.DialContext(ctx, "tcp", net.JoinHostPort(ip.String(), port))
			}
			return nil, errors.New("non-public address")
		}}
		client := http.Client{Transport: tr, Timeout: 15 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
		req, e := http.NewRequestWithContext(ctx, "GET", src, nil)
		if e != nil {
			return nil, errors.New("图片 URL 无效")
		}
		resp, e := client.Do(req)
		if e != nil {
			return nil, errors.New("无法读取公网 HTTPS 图片")
		}
		defer resp.Body.Close()
		if resp.StatusCode != 200 {
			return nil, fmt.Errorf("图片 HTTP %d", resp.StatusCode)
		}
		data, err = io.ReadAll(io.LimitReader(resp.Body, limit+1))
	}
	if err != nil || len(data) > limit {
		return nil, errors.New("图片数据无效或超过 5 MB")
	}
	mime := http.DetectContentType(data)
	switch mime {
	case "image/png", "image/jpeg", "image/webp":
	default:
		return nil, errors.New("请使用 PNG、JPEG 或 WebP")
	}
	return map[string]string{"raw": base64.StdEncoding.EncodeToString(data), "mediaType": mime}, nil
}

func ProviderVault() (cipher.AEAD, error) { return vault() }
