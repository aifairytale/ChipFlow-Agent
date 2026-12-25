package modelbuilder

import (
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"sort"
)

type teamoField struct {
	Type        string                 `json:"type"`
	Description string                 `json:"description,omitempty"`
	Properties  map[string]*teamoField `json:"properties,omitempty"`
	Required    []string               `json:"required,omitempty"`
	Closed      *bool                  `json:"additionalProperties,omitempty"`
	Items       *teamoField            `json:"items,omitempty"`
}

func teamoSchema(raw string) (*teamoField, error) {
	var root teamoField
	if json.Unmarshal([]byte(raw), &root) != nil || root.Type != "object" {
		return nil, errors.New("输出需要有效的对象结构")
	}
	if err := root.close("output"); err != nil {
		return nil, err
	}
	return &root, nil
}

// Both providers require closed objects. Use a stable key order so the schema
// is identical between turns, including nested arrays and objects.
func (f *teamoField) close(path string) error {
	if f == nil {
		return fmt.Errorf("%s 缺少类型", path)
	}
	switch f.Type {
	case "object":
		if len(f.Properties) == 0 {
			return fmt.Errorf("%s 需要定义子字段", path)
		}
		f.Closed = new(bool)
		f.Required = nil
		for k, child := range f.Properties {
			if k == "" {
				return fmt.Errorf("%s 的输出字段名不能为空", path)
			}
			if err := child.close(path + "." + k); err != nil {
				return err
			}
			f.Required = append(f.Required, k)
		}
		sort.Strings(f.Required)
	case "array":
		return f.Items.close(path + "[]")
	case "integer", "number", "boolean", "string":
	default:
		return fmt.Errorf("%s 输出类型不受支持", path)
	}
	return nil
}
func (f *teamoField) validate(v any, path string) error {
	valid := false
	switch f.Type {
	case "object", "json_object":
		o, ok := v.(map[string]any)
		if ok && f.Type == "json_object" {
			return nil
		}
		if ok {
			for _, key := range f.Required {
				if err := f.Properties[key].validate(o[key], path+"."+key); err != nil {
					return err
				}
			}
			valid = len(o) == len(f.Properties)
		}
	case "array":
		list, ok := v.([]any)
		if ok {
			for i, x := range list {
				if err := f.Items.validate(x, fmt.Sprintf("%s[%d]", path, i)); err != nil {
					return err
				}
			}
		}
		valid = ok
	case "integer", "number":
		n, ok := v.(float64)
		valid = ok && (f.Type == "number" || math.Trunc(n) == n)
	case "string":
		_, valid = v.(string)
	case "boolean":
		_, valid = v.(bool)
	}
	if !valid {
		return fmt.Errorf("TeamoRouter 返回值不符合节点输出结构，检查 %s（%s）", path, f.Type)
	}
	return nil
}

func (m *teamoModel) checkOutput(s string) (string, error) {
	if m.output == nil {
		return s, nil
	}
	var data map[string]any
	if json.Unmarshal([]byte(s), &data) != nil || data == nil {
		return "", errors.New("TeamoRouter 未返回有效 JSON 对象")
	}
	if err := m.output.validate(data, "output"); err != nil {
		return "", err
	}
	if m.unwrap != "" {
		return data[m.unwrap].(string), nil
	}
	return s, nil
}
