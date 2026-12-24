package modelmgr

import (
	"context"
	"crypto/aes"
	"crypto/cipher"
	"database/sql/driver"
	"errors"
	"github.com/DATA-DOG/go-sqlmock"
	"github.com/coze-dev/coze-studio/backend/api/model/admin/config"
	"github.com/coze-dev/coze-studio/backend/api/model/app/developer_api"
	"github.com/coze-dev/coze-studio/backend/bizpkg/config/modelmgr/internal/model"
	"github.com/coze-dev/coze-studio/backend/bizpkg/config/modelmgr/internal/query"
	"github.com/coze-dev/coze-studio/backend/infra/storage"
	"gorm.io/driver/mysql"
	"gorm.io/gorm"
	"strings"
	"testing"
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

type providerTestStorage struct{ storage.Storage }

func (providerTestStorage) GetObjectUrl(context.Context, string, ...storage.GetOptFn) (string, error) {
	return "", nil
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
