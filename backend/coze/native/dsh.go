package externalagents

import (
	"bytes"
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/coze-dev/coze-studio/backend/bizpkg/config"
)

// Keep the provider credential inside Coze. The local agent receives a short-lived
// handle to a single model, never an account key or a user-controlled upstream.
type dshConnection struct {
	model, endpoint, key string
}

func dshEndpoint(base string) (string, error) {
	base = strings.TrimRight(strings.TrimSpace(base), "/")
	if base == "" {
		base = "https://api.deepseek.com"
	}
	u, e := url.Parse(base)
	if e != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		return "", errors.New("DSH 需要支持 Messages 的 HTTPS 服务地址")
	}
	if strings.EqualFold(u.Hostname(), "api.deepseek.com") && (u.Path == "" || u.Path == "/v1") {
		base = "https://api.deepseek.com/anthropic"
	}
	if !strings.HasSuffix(base, "/v1") {
		base += "/v1"
	}
	return base + "/messages", nil
}

func activeDSHModel(ctx context.Context) (*dshConnection, error) {
	models, e := config.ModelConf().GetOnlineModelList(ctx)
	if e != nil {
		return nil, errors.New("DSH 无法读取 Coze 的 DeepSeek 供应商配置")
	}
	for _, name := range []string{"deepseek-v4-flash", "deepseek-flash", "deepseek-v4-pro", "deepseek-v4-flash-vision-exp"} {
		for _, m := range models {
			if m == nil || m.Provider == nil || m.Provider.ModelClass.String() != "DeekSeek" || m.Connection == nil || m.Connection.BaseConnInfo == nil {
				continue
			}
			b := m.Connection.BaseConnInfo
			if b.Model != name || b.APIKey == "" {
				continue
			}
			endpoint, err := dshEndpoint(b.BaseURL)
			if err != nil {
				return nil, err
			}
			return &dshConnection{model: name, endpoint: endpoint, key: b.APIKey}, nil
		}
	}
	return nil, errors.New("请在 Coze 模型供应商中配置 DeepSeek 并启用 Flash 或 V4 Pro")
}

func (d *dshConnection) serve(dir, id string) (func(), error) {
	path := filepath.Join(dir, id+".sock")
	l, e := net.Listen("unix", path)
	if e != nil {
		return nil, e
	}
	if e = os.Chmod(path, 0600); e != nil {
		l.Close()
		return nil, e
	}
	srv := &http.Server{Handler: d.messages(id), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 45 * time.Second, IdleTimeout: 5 * time.Second}
	go srv.Serve(l)
	return func() { _ = srv.Close() }, nil
}

func (d *dshConnection) messages(id string) http.Handler {
	client := &http.Client{Timeout: 9 * time.Minute, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || subtle.ConstantTimeCompare([]byte(r.Header.Get("X-Api-Key")), []byte(id)) != 1 {
			w.WriteHeader(http.StatusForbidden)
			return
		}
		if r.URL.RequestURI() != "/v1/messages" {
			w.WriteHeader(http.StatusForbidden)
			return
		}
		body, e := io.ReadAll(http.MaxBytesReader(w, r.Body, 48<<20))
		var payload struct{ Model string }
		if e != nil || json.Unmarshal(body, &payload) != nil || payload.Model != d.model {
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		req, e := http.NewRequestWithContext(r.Context(), http.MethodPost, d.endpoint, bytes.NewReader(body))
		if e != nil {
			w.WriteHeader(http.StatusBadGateway)
			return
		}
		req.Header.Set("X-Api-Key", d.key)
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Anthropic-Version", "2023-06-01")
		if beta := r.Header.Get("Anthropic-Beta"); beta != "" {
			req.Header.Set("Anthropic-Beta", beta)
		}
		res, e := client.Do(req)
		if e != nil {
			w.WriteHeader(http.StatusBadGateway)
			return
		}
		defer res.Body.Close()
		w.Header().Set("Cache-Control", "no-store")
		if res.StatusCode < 200 || res.StatusCode >= 300 {
			// Never echo upstream diagnostics (some gateways include credentials).
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(res.StatusCode)
			_, _ = io.WriteString(w, `{"type":"error","error":{"type":"api_error","message":"Coze DeepSeek provider rejected the request"}}`)
			return
		}
		w.Header().Set("Content-Type", res.Header.Get("Content-Type"))
		buf := make([]byte, 32<<10)
		for {
			n, err := res.Body.Read(buf)
			if n > 0 {
				if _, e = w.Write(buf[:n]); e != nil {
					return
				}
				if f, ok := w.(http.Flusher); ok {
					f.Flush()
				}
			}
			if err != nil {
				return
			}
		}
	})
}
