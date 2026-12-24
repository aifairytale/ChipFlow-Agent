// Run from the pinned Coze backend in WSL. Registration uses the same validated,
// encrypted resource path as Studio. No login cookie or token is printed.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/coze-dev/coze-studio/backend/domain/externalagents"
)

func main() {
	if err := register(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
func register() error {
	const root = "/opt/ai-local/coze-studio-0.5.1/chipflow"
	dir := filepath.Join(root, "agents")
	var local struct{ Origin, User, Space string }
	b, e := os.ReadFile(filepath.Join(dir, ".dsh-local.json"))
	if e != nil || json.Unmarshal(b, &local) != nil || !regexp.MustCompile(`^http://172\.(1[6-9]|2[0-9]|3[01])\.[0-9]+\.1:19095$`).MatchString(local.Origin) {
		return fmt.Errorf("start the private DSH service first")
	}
	uid, e := strconv.ParseInt(local.User, 10, 64)
	if e != nil || uid <= 0 {
		return fmt.Errorf("invalid Studio user")
	}
	space, e := strconv.ParseInt(local.Space, 10, 64)
	if e != nil || space <= 0 {
		return fmt.Errorf("invalid Studio space")
	}
	os.Setenv("CHIPFLOW_AGENT_DIR", dir)
	os.Setenv("CHIPFLOW_AGENT_KEY_FILE", filepath.Join(root, "agent.key"))
	os.Setenv("CHIPFLOW_A2A_ORIGINS", local.Origin)
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	manage := func(op string, r externalagents.Record) (any, error) {
		return externalagents.Manage(ctx, uid, space, op, r)
	}
	existing, e := manage("list", externalagents.Record{})
	if e != nil {
		return e
	}
	var id string
	for _, asset := range existing.([]externalagents.Asset) {
		if asset.Endpoint == local.Origin {
			id = asset.ID
			break
		}
	}
	if id == "" {
		token, e := os.ReadFile(filepath.Join(root, "dsh.token"))
		if e != nil {
			return e
		}
		record := externalagents.Record{Asset: externalagents.Asset{Name: "DSH", Endpoint: local.Origin}, Token: strings.TrimSpace(string(token))}
		object, e := manage("create", record)
		if e != nil {
			return e
		}
		id = object.(externalagents.Asset).ID
	}
	result, e := manage("test", externalagents.Record{Asset: externalagents.Asset{ID: id}})
	if e != nil {
		return e
	}
	asset := result.(externalagents.Asset)
	if asset.Runtime != "dsh" || asset.Options == nil || len(asset.Options.Profiles) == 0 {
		return fmt.Errorf("DSH missing capabilities")
	}
	fmt.Printf("DSH registered for space %d, asset %s, profiles %d, default %s\n", space, id, len(asset.Options.Profiles), asset.Options.DefaultProfile)
	return nil
}
