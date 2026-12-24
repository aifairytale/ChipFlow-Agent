package modelbuilder

import "testing"

func TestFlashOptions(t *testing.T) {
	body := map[string]any{"temperature": 1, "max_tokens": 1024}
	o, err := parseFlashOptions(`{"thinking":false,"temperature":0,"top_p":1,"stop":["END"]}`)
	if err != nil || o.apply(body) != nil || body["temperature"] != float64(0) || body["top_p"] != nil || body["max_tokens"] != nil {
		t.Fatal(body, err)
	}
	body["tools"] = []any{"function"}
	o.Search = true
	if o.apply(body) != nil || len(body["tools"].([]any)) != 2 || body["temperature"] != nil {
		t.Fatal(body)
	}
	o.Format = "json_object"
	if o.apply(body) == nil {
		t.Fatal("web with JSON")
	}
	if _, err = parseFlashOptions(`{"top_p":0.3}`); err == nil {
		t.Fatal("invalid top_p")
	}
}
