package conf

import (
	"context"
	"os"
	"path/filepath"
	"testing"
)

func TestEPRJ3Catalog(t *testing.T) {
	prevPlugins, prevTools := pluginProducts, toolProducts
	defer func() { pluginProducts, toolProducts = prevPlugins, prevTools }()
	root := t.TempDir()
	folder := filepath.Join(root, "pluginproduct")
	if e := os.Mkdir(folder, 0700); e != nil {
		t.Fatal(e)
	}
	meta := filepath.Join(folder, "plugin_meta.yaml")
	if e := os.WriteFile(meta, []byte("[]"), 0600); e != nil {
		t.Fatal(e)
	}
	ctx := context.Background()
	if e := loadPluginProductMeta(ctx, root); e != nil {
		t.Fatal(e)
	}
	if cli, ok := GetPluginProduct(986); !ok || cli.Info.Manifest.NameForHuman != "EasyEDA CLI" || len(cli.ToolIDs) != 21 {
		t.Fatal("missing original CLI plugin")
	}
	p, ok := GetPluginProduct(987)
	if !ok || len(p.ToolIDs) != 54 || p.Info.Manifest.NameForHuman != "EasyEDA EPRJ3" {
		t.Fatalf("EPRJ3 configuration missing or incomplete: %+v", p)
	}
	names := map[string]bool{}
	for i, id := range p.ToolIDs {
		item, ok := GetToolProduct(id)
		if !ok || id != int64(9870001+i) || item.Info.PluginID != 987 {
			t.Fatal(id)
		}
		name := item.Info.GetName()
		if name == "" || names[name] || item.Info.GetDesc() == "" {
			t.Fatal(name)
		}
		names[name] = true
		if _, e := item.Info.Operation.ToEinoSchemaParameterInfo(ctx); e != nil {
			t.Error(name, e)
		}
	}
	for _, invalid := range []string{"- plugin_id: 987", "- plugin_id: 901\n  tools:\n    - tool_id: 9870044"} {
		if e := os.WriteFile(meta, []byte(invalid), 0600); e != nil {
			t.Fatal(e)
		}
		if e := loadPluginProductMeta(ctx, root); e == nil {
			t.Fatal("duplicate EPRJ3 id")
		}
	}
}
