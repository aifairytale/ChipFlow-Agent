package modelmgr

import (
	"context"
	"crypto/aes"
	"crypto/cipher"
	"database/sql/driver"
	"encoding/json"
	"errors"
	"os"
	"regexp"
	"strconv"
	"strings"
	"testing"

	"github.com/DATA-DOG/go-sqlmock"
	"github.com/coze-dev/coze-studio/backend/api/model/admin/config"
	"github.com/coze-dev/coze-studio/backend/api/model/app/developer_api"
	"github.com/coze-dev/coze-studio/backend/bizpkg/config/modelmgr/internal/model"
	"github.com/coze-dev/coze-studio/backend/bizpkg/config/modelmgr/internal/query"
	"github.com/coze-dev/coze-studio/backend/infra/storage"
	"github.com/coze-dev/coze-studio/backend/pkg/ctxcache"
	driverMySQL "github.com/go-sql-driver/mysql"
	"gorm.io/driver/mysql"
	"gorm.io/gorm"
)

func TestProviderAdminGrouping(t *testing.T) {
	groups := []*config.ProviderModelList{{Provider: &config.ModelProvider{ModelClass: developer_api.ModelClass_GPT}}}
	var rows []*model.ModelInstance
	add := func(id int64, base string, extra string) {
		item := &config.Model{ID: id, Status: config.ModelStatus_StatusInUse}
		groups[0].ModelList = append(groups[0].ModelList, item)
		rows = append(rows, &model.ModelInstance{ID: id, Connection: &config.Connection{BaseConnInfo: &config.BaseConnectionInfo{BaseURL: base, APIKey: "fake-secret"}}, Extra: extra})
	}
	add(1, "https://example.org/proxy", "")
	add(2, "https://example.org/proxy", `{"Provider":{"Disabled":true,"Group":"https://open.bigmodel.cn/api/paas/v4"}}`)
	add(3, "https://api.moonshot.cn/v1/", "")
	add(4, "https://api.minimaxi.com/v1", "")
	add(5, "https://tokenhub.tencentmaas.com/v1", "")
	for i, row := range rows {
		row.Provider = &config.ModelProvider{ModelClass: developer_api.ModelClass_GPT, IconURL: "native-logo"}
		icon := workflowProviderIcon(row)
		if (i == 0 && icon != "native-logo") || (i > 0 && !strings.HasPrefix(icon, "data:image/svg+xml;base64,")) {
			t.Fatal("driver icon did not match supplier")
		}
	}
	result := groupAdminModels(groups, rows)
	if len(result) != 5 {
		t.Fatalf("got %d groups", len(result))
	}
	for i, group := range result {
		if len(group.ModelList) != 1 || group.ModelList[0].ID != int64(i+1) {
			t.Fatalf("model grouped incorrectly at %d", i)
		}
		if group.ModelList[0].Connection != nil {
			t.Fatal("raw connection copied")
		}
		if (i == 1) != (group.ModelList[0].Status == config.ModelStatus_StatusDefault) {
			t.Fatal("wrong enabled state")
		}
	}
}

func TestProviderCredentialHealth(t *testing.T) {
	a := credential{Secret: "test", BaseURL: "https://example.org/a"}
	b := a
	b.BaseURL = "https://example.org/b"
	if a.id() == b.id() || a.nextCheck() != 0 {
		t.Fatal("credential must start unverified and be scoped to URL")
	}
	a.Checked = 100
	if a.nextCheck() != 400 {
		t.Fatal("failed probe cache")
	}
	a.Verified = 100
	if a.nextCheck() != 43300 {
		t.Fatal("success cache")
	}
	row := &model.ModelInstance{Extra: `{"enable_base64_url":true,"Provider":{"Disabled":true}}`, UpdatedAt: 42}
	if err := updateProviderState(row, nil, []byte("sealed"), "test"); err != nil {
		t.Fatal(err)
	}
	if !providerDisabled(row) || providerGroup(row) != "test" || row.UpdatedAt != 42 {
		t.Fatal("check changed settings")
	}
}

func TestProviderCredentialEditing(t *testing.T) {
	old := credential{Alias: "first", Secret: "fixture-key", BaseURL: "https://example.invalid/v1", Verified: 90, Checked: 90}
	other := credential{Alias: "second", Secret: "other-key", BaseURL: old.BaseURL}
	pool := map[string]credential{old.id(): old, other.id(): other}
	r := ProviderChange{Action: "edit", Class: "GPT", Alias: " renamed ", BaseURL: old.BaseURL}
	k, err := editCredential(r, old, pool)
	if err != nil || k.Secret != old.Secret || k.Alias != "renamed" || k.Verified != 90 {
		t.Fatal("name-only edit changed connection")
	}
	r.Key = other.Secret
	if _, err := editCredential(r, old, pool); err != duplicateKey {
		t.Fatal("accepted duplicate")
	}
	r.Key = ""
	r.BaseURL = "https://example.invalid/v2"
	k, err = editCredential(r, old, pool)
	if err != nil || k.Secret != old.Secret || k.id() == old.id() || k.Checked != 0 || k.Verified != 0 {
		t.Fatal("path edit did not reset health")
	}
	for _, url := range []string{"http://example.invalid/v1", "https://other.invalid", "https://example.invalid:9443", ""} {
		r.BaseURL = url
		if _, err := editCredential(r, old, pool); err != endpointChanged {
			t.Fatal("would forward the old key to another origin")
		}
	}
	r.BaseURL = "https://new.invalid/v1/"
	r.Key = "replacement"
	k, err = editCredential(r, old, pool)
	if err != nil || k.Secret != r.Key || k.BaseURL != "https://new.invalid/v1" || k.Verified != 0 {
		t.Fatal("rotation failed")
	}
}

type providerTestStorage struct{ storage.Storage }

func (providerTestStorage) GetObjectUrl(context.Context, string, ...storage.GetOptFn) (string, error) {
	return "", nil
}

// Run only against a disposable, empty copy of the model_instance schema.
// This covers GORM's real soft-delete scopes and MySQL's JSON serialization.
func TestProviderLifecycleMySQL(t *testing.T) {
	name := os.Getenv("CHIPFLOW_TEST_SCHEMA")
	if name == "" {
		t.Skip("needs a disposable MySQL schema")
	}
	if !regexp.MustCompile(`^chipflow_provider_test_[0-9]+$`).MatchString(name) {
		t.Fatal("unsafe test schema name")
	}
	dsn := driverMySQL.NewConfig()
	dsn.Net, dsn.Addr, dsn.DBName, dsn.ParseTime = "tcp", "127.0.0.1:3306", name, true
	dsn.User, dsn.Passwd = "root", os.Getenv("MYSQL_ROOT_PASSWORD")
	db, err := gorm.Open(mysql.Open(dsn.FormatDSN()), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	defer sqlDB.Close()
	var count int64
	if err = db.Unscoped().Model(&model.ModelInstance{}).Count(&count).Error; err != nil || count != 0 {
		t.Fatal("expected an empty test table")
	}
	oldQ, oldInstance, oldMeta := *query.Q, query.ModelInstance, modelMetaConf
	defer func() { *query.Q, query.ModelInstance, modelMetaConf = oldQ, oldInstance, oldMeta }()
	query.SetDefault(db)
	modelMetaConf = &ModelMetaConf{Provider2Models: map[string]map[string]ModelMeta{"GPT": {"default": {
		DisplayInfo: &config.DisplayInfo{}, Capability: &developer_api.ModelAbility{}, Parameters: []*developer_api.ModelParameter{},
	}}}}
	c := &ModelConfig{oss: providerTestStorage{}}
	ctx := ctxcache.Init(context.Background())
	ctxcache.Store(ctx, doNotUseOldModelFlagContextKey, false)
	block, err := aes.NewCipher(make([]byte, 32))
	if err != nil {
		t.Fatal(err)
	}
	vault, err := cipher.NewGCMWithRandomNonce(block)
	if err != nil {
		t.Fatal(err)
	}
	const endpoint = "https://demo.invalid/v1"
	const key = "primary-fixture-key"
	const rotated = "rotated-fixture-key"
	const spare = "spare-fixture-key"
	verify := func(m *Model) error {
		if m.Connection.BaseConnInfo.APIKey != rotated {
			t.Fatal("wrong retained credential")
		}
		return nil
	}
	call := func(r ProviderChange) ([]providerView, error) {
		if r.Class == "" {
			r.Class = "GPT"
		}
		return c.Providers(ctx, r, vault, verify)
	}
	must := func(r ProviderChange) {
		t.Helper()
		if _, e := call(r); e != nil {
			t.Fatalf("%s: %v", r.Action, e)
		}
	}
	view := func() providerView {
		t.Helper()
		vs, e := call(ProviderChange{Action: "list"})
		if e != nil {
			t.Fatal(e)
		}
		raw, _ := json.Marshal(vs)
		if strings.Contains(string(raw), "fixture-key") {
			t.Fatal("credential disclosed in supplier response")
		}
		for _, v := range vs {
			if v.Class == "GPT" && v.Endpoint == "" {
				return v
			}
		}
		t.Fatal("supplier disappeared")
		return providerView{}
	}
	must(ProviderChange{Action: "add", Alias: "first", Key: key, BaseURL: endpoint, Names: []string{"one", "two", "one"}})
	v := view()
	if len(v.Models) != 2 || len(v.Keys) != 1 || v.Current == "" {
		t.Fatal("unexpected initial model selection")
	}
	a, b := v.Models[0]["id"].(string), v.Models[1]["id"].(string)
	must(ProviderChange{Action: "toggle", ID: a, Enabled: false})
	must(ProviderChange{Action: "add", Alias: "spare", Key: spare, BaseURL: endpoint, Names: []string{"unused"}})
	if _, e := call(ProviderChange{Action: "edit", Select: v.Current, Alias: "new", BaseURL: "https://other.invalid"}); e != endpointChanged {
		t.Fatal("accepted a cross-host move with no new key")
	}
	must(ProviderChange{Action: "edit", Select: v.Current, Alias: "new", Key: rotated, BaseURL: "https://other.invalid"})
	v = view()
	if len(v.Models) != 2 || len(v.Keys) != 2 || !strings.HasPrefix(v.Keys[v.Current], "new ") || v.URLs[v.Current] != "https://other.invalid" {
		t.Fatal("edited credential missing")
	}
	for _, m := range v.Models {
		if m["key"] != v.Current || m["enabled"] != (m["id"] != a) {
			t.Fatal("editing reset model state")
		}
	}
	if _, e := call(ProviderChange{Action: "remove", Select: v.Current}); e == nil {
		t.Fatal("removed active key")
	}
	if _, e := call(ProviderChange{Action: "delete_model", Class: "Claude", ID: b}); e == nil {
		t.Fatal("cross-supplier deletion")
	}
	must(ProviderChange{Action: "delete_model", ID: a})
	if v = view(); len(v.Models) != 1 || v.Models[0]["id"] != b || len(v.Keys) != 2 {
		t.Fatal("lost sibling model or key")
	}
	must(ProviderChange{Action: "delete_model", ID: b})
	if v = view(); len(v.Models) != 0 || v.Current == "" || len(v.Keys) != 2 {
		t.Fatal("lost pool after removing last model")
	}
	id, _ := strconv.ParseInt(b, 10, 64)
	if _, err = c.getModelByID(ctx, id); err == nil {
		t.Fatal("removed model still executable")
	}
	for _, r := range []string{a, b} {
		var row model.ModelInstance
		if err = db.Unscoped().Where("id = ?", r).First(&row).Error; err != nil || !providerDisabled(&row) || !row.DeletedAt.Valid || row.Connection.BaseConnInfo.APIKey != "" {
			t.Fatal("deleted row retained access")
		}
	}
	must(ProviderChange{Action: "edit", Select: v.Current, Alias: "retained", BaseURL: v.URLs[v.Current]})
	for id := range v.Keys {
		if id != v.Current {
			must(ProviderChange{Action: "remove", Select: id})
		}
	}
	must(ProviderChange{Action: "models", Select: v.Current, Names: []string{"one"}})
	if v = view(); len(v.Models) != 1 || len(v.Keys) != 1 || v.Models[0]["id"] == a || v.Models[0]["id"] == b || !strings.HasPrefix(v.Keys[v.Current], "retained ") {
		t.Fatal("failed to add model with retained key")
	}
	must(ProviderChange{Action: "delete_model", ID: v.Models[0]["id"].(string)})
	must(ProviderChange{Action: "remove", Select: v.Current})
	if v = view(); v.Current != "" || len(v.Keys) != 0 || len(v.Models) != 0 {
		t.Fatal("last credential not removed")
	}
}

type recordedExtra struct{ text string }

func (s *recordedExtra) Match(value driver.Value) bool {
	text, ok := value.(string)
	if ok {
		s.text = text
	}
	return ok && !strings.Contains(text, "fake-secret")
}

func TestProviderAutomaticCheck(t *testing.T) {
	sqlDB, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer sqlDB.Close()
	db, err := gorm.Open(mysql.New(mysql.Config{Conn: sqlDB, SkipInitializeWithVersion: true}), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	oldQ, oldInstance, oldMeta := *query.Q, query.ModelInstance, modelMetaConf
	defer func() { *query.Q, query.ModelInstance, modelMetaConf = oldQ, oldInstance, oldMeta }()
	query.SetDefault(db)
	modelMetaConf = &ModelMetaConf{Provider2Models: map[string]map[string]ModelMeta{"GPT": {"default": {DisplayInfo: &config.DisplayInfo{}}}}}
	c := &ModelConfig{oss: providerTestStorage{}}
	block, err := aes.NewCipher(make([]byte, 32))
	if err != nil {
		t.Fatal(err)
	}
	vault, err := cipher.NewGCMWithRandomNonce(block)
	if err != nil {
		t.Fatal(err)
	}
	const endpoint = "https://example.invalid/v1"
	key := credential{Secret: "fake-secret", BaseURL: endpoint}
	request := ProviderChange{Action: "test", Class: "GPT", Endpoint: endpoint, Select: key.id(), Names: []string{"probe-model"}, Auto: true}
	state := &recordedExtra{text: "{}"}
	read := func(write bool) {
		rows := sqlmock.NewRows([]string{"id", "provider", "connection", "display_info", "extra", "updated_at"}).
			AddRow(int64(7), []byte(`{"model_class":1}`), []byte(`{"base_conn_info":{"model":"probe-model","api_key":"fake-secret","base_url":"https://example.invalid/v1"}}`), []byte(`{"name":"Example"}`), state.text, int64(12000))
		mock.ExpectBegin()
		mock.ExpectQuery("SELECT .*model_instance.*FOR UPDATE").WillReturnRows(rows)
		if write {
			mock.ExpectExec("UPDATE .*model_instance.* SET .*extra.* WHERE .*id").WithArgs(state, int64(7)).WillReturnResult(sqlmock.NewResult(0, 1))
		}
		mock.ExpectCommit()
	}
	calls := 0
	probe := func(m *Model) error {
		calls++
		b := m.Connection.BaseConnInfo
		if b.Model != "probe-model" || b.APIKey != key.Secret || b.BaseURL != endpoint {
			t.Fatal("wrong probe target")
		}
		if calls > 1 {
			return errors.New("simulated rejection")
		}
		return nil
	}
	run := func(r ProviderChange) ([]providerView, error) {
		return c.Providers(context.Background(), r, vault, probe)
	}
	status := func() providerView {
		read(false)
		list, e := run(ProviderChange{Action: "list"})
		if e != nil {
			t.Fatal(e)
		}
		for _, p := range list {
			if p.Class == "GPT" && p.Endpoint == endpoint {
				return p
			}
		}
		t.Fatal("missing supplier")
		return providerView{}
	}
	read(false)
	read(true)
	if _, err = run(request); err != nil {
		t.Fatalf("automatic check: %v (%v)", err, mock.ExpectationsWereMet())
	}
	if p := status(); p.Verified[key.id()] == 0 || p.NextCheck[key.id()] == 0 || p.Updated != 12 {
		t.Fatal("success not persisted")
	}
	read(false)
	if _, err = run(request); err != nil || calls != 1 {
		t.Fatal("cached key sent another request")
	}
	request.Auto = false
	read(false)
	read(true)
	if _, err = run(request); err == nil {
		t.Fatal("rejected request reported success")
	}
	if p := status(); p.Verified[key.id()] != 0 || p.NextCheck[key.id()] == 0 {
		t.Fatal("stale successful verification")
	}
	request.Auto = true
	read(false)
	if _, err = run(request); err != nil || calls != 2 {
		t.Fatal("failure cooldown missing")
	}
	if err = mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}
