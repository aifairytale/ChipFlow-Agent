package externalagents

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"fmt"
	"io"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"
	"unicode"
	"unicode/utf8"

	"gopkg.in/yaml.v3"
)

const (
	maxZip      = 8 << 20
	maxExpanded = 32 << 20
	maxEntries  = 4096
	maxDoc      = 64 << 10
	pageSize    = 80
)

type bundle struct {
	data  []byte
	root  string
	files map[string]*zip.File
}

type SkillFile struct {
	Name     string `json:"name"`
	Size     int    `json:"size"`
	Runnable bool   `json:"runnable"`
}

func safeName(name string) bool {
	return name != "" && name != "." && name != ".." && !strings.HasPrefix(name, "../") &&
		len(name) <= 512 && utf8.ValidString(name) && !path.IsAbs(name) && path.Clean(name) == name &&
		!strings.ContainsAny(name, "\\:") && strings.IndexFunc(name, unicode.IsControl) < 0
}
func runnable(name string) bool {
	switch path.Ext(name) {
	case ".js", ".mjs", ".cjs", ".py":
		return true
	}
	return false
}

func openBundle(data []byte, validate bool) (*bundle, error) {
	if len(data) > maxZip {
		return nil, errors.New("压缩包超过 8 MB")
	}
	z, e := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if e != nil || len(z.File) > maxEntries {
		return nil, errors.New("压缩包无效或文件数超过 4096")
	}
	var rootFile string
	seen := map[string]bool{}
	var total uint64
	for _, f := range z.File {
		name := strings.TrimSuffix(f.Name, "/")
		if !safeName(name) || f.Flags&1 != 0 || !(f.Mode().IsRegular() || f.Mode().IsDir()) || f.NonUTF8 && !utf8.ValidString(f.Name) {
			return nil, errors.New("压缩包包含不安全的路径、链接、加密或特殊文件")
		}
		key := strings.ToLower(name)
		if seen[key] {
			return nil, fmt.Errorf("重复文件 %s", name)
		}
		seen[key] = true
		if f.Mode().IsDir() {
			continue
		}
		if f.UncompressedSize64 > maxZip {
			return nil, errors.New("单个文件不能超过 8 MB")
		}
		total += f.UncompressedSize64
		if total > maxExpanded {
			return nil, errors.New("解压后不能超过 32 MB")
		}
		for _, part := range strings.Split(key, "/") {
			if part == ".git" || part == ".env" || part == ".ssh" || part == "node_modules" || part == ".venv" {
				return nil, errors.New("请排除 .git、密钥和本地依赖目录")
			}
		}
		if strings.EqualFold(path.Base(name), "SKILL.md") && strings.Count(name, "/") <= 1 {
			if rootFile != "" {
				return nil, errors.New("每个压缩包仅支持一个技能，请单独打包包含 SKILL.md 的目录")
			}
			rootFile = name
		}
		if validate {
			r, err := f.Open()
			if err != nil {
				return nil, err
			}
			n, err := io.Copy(io.Discard, io.LimitReader(r, int64(f.UncompressedSize64)+1))
			r.Close()
			if err != nil || n != int64(f.UncompressedSize64) {
				return nil, errors.New("文件损坏或超出声明大小")
			}
		}
	}
	if rootFile == "" {
		return nil, errors.New("根目录或一级子目录中缺少 SKILL.md")
	}
	b := &bundle{data: data, root: strings.TrimSuffix(rootFile, path.Base(rootFile)), files: map[string]*zip.File{}}
	for _, f := range z.File {
		if f.Mode().IsDir() {
			continue
		}
		if !strings.HasPrefix(f.Name, b.root) {
			return nil, errors.New("请只压缩技能目录，避免包含目录外文件")
		}
		key := strings.TrimPrefix(f.Name, b.root)
		if f.Name == rootFile {
			key = "SKILL.md"
		}
		b.files[key] = f
	}
	for name := range b.files {
		for dir := path.Dir(name); dir != "."; dir = path.Dir(dir) {
			if b.files[dir] != nil {
				return nil, errors.New("文件和目录同名")
			}
		}
	}
	return b, nil
}

func parseSkill(input string) (Skill, *bundle, error) {
	var s Skill
	data, err := base64.StdEncoding.DecodeString(input)
	if err != nil || len(data) > maxZip {
		return s, nil, errors.New("请上传不超过 8 MB 的技能包")
	}
	var b *bundle
	if bytes.HasPrefix(data, []byte("PK")) {
		b, err = openBundle(data, true)
		if err != nil {
			return s, nil, err
		}
		f := b.files["SKILL.md"]
		r, e := f.Open()
		if e != nil {
			return s, nil, e
		}
		data, err = io.ReadAll(io.LimitReader(r, maxDoc+1))
		r.Close()
		s.FileCount = len(b.files)
		s.Digest = fmt.Sprintf("%x", sha256.Sum256(b.data))
		for n, f := range b.files {
			s.Expanded += int(f.UncompressedSize64)
			if runnable(n) {
				s.ScriptCount++
			}
		}
	}
	if err != nil || len(data) > maxDoc || !utf8.Valid(data) || bytes.IndexByte(data, 0) >= 0 {
		return s, nil, errors.New("SKILL.md 需为 UTF-8 文本，最多 64 KB")
	}
	text := strings.TrimSpace(strings.ReplaceAll(strings.TrimPrefix(string(data), "\ufeff"), "\r\n", "\n"))
	if strings.HasPrefix(text, "---\n") {
		front, body, ok := strings.Cut(text[4:]+"\n", "\n---\n")
		var meta struct {
			Name        string
			Description string
		}
		if !ok || yaml.Unmarshal([]byte(front), &meta) != nil {
			return s, nil, errors.New("技能头部 YAML 格式错误")
		}
		s.Name, s.Description, text = meta.Name, meta.Description, strings.TrimSpace(body)
	}
	if text == "" {
		return s, nil, errors.New("技能正文为空")
	}
	s.Body = text
	return s, b, nil
}

func inspectSkill(input string) (Skill, error) {
	s, _, e := parseSkill(input)
	return s, e
}

// Encrypt components separately so listing many skills never decodes their ZIPs.
func sealFile(dir, name, aad string, raw []byte) error {
	v, e := vault()
	if e != nil {
		return e
	}
	if e = os.MkdirAll(dir, 0700); e != nil {
		return e
	}
	tmp, e := os.CreateTemp(dir, ".skill-*")
	if e != nil {
		return e
	}
	defer os.Remove(tmp.Name())
	_, e = tmp.Write(v.Seal(nil, nil, raw, []byte(aad)))
	if e == nil {
		e = tmp.Sync()
	}
	closeErr := tmp.Close()
	if e != nil {
		return e
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(tmp.Name(), filepath.Join(dir, name))
}
func unsealFile(dir, name, aad string) ([]byte, error) {
	data, e := os.ReadFile(filepath.Join(dir, name))
	if e != nil {
		return nil, e
	}
	v, e := vault()
	if e != nil {
		return nil, e
	}
	return v.Open(nil, nil, data, []byte(aad))
}
func readBundle(dir string, s Skill) (*bundle, error) {
	if !validID.MatchString(s.BundleID) {
		return nil, errors.New("此技能只有说明，未上传完整技能包")
	}
	data, e := unsealFile(dir, s.BundleID+".skillpkg", dir+"/"+s.ID+"/"+s.BundleID)
	if e != nil {
		return nil, errors.New("无法读取技能包，请重新上传")
	}
	return openBundle(data, false)
}

func skillFiles(dir string, s Skill, query string, offset int, scripts bool) (any, error) {
	var b *bundle
	if s.BundleID != "" {
		var e error
		b, e = readBundle(dir, s)
		if e != nil {
			return nil, e
		}
	}
	return bundleFiles(s, b, query, offset, scripts, pageSize)
}

func bundleFiles(s Skill, b *bundle, query string, offset int, scripts bool, limit int) (any, error) {
	var files []SkillFile
	if b != nil {
		for name, f := range b.files {
			if name == "SKILL.md" {
				continue
			}
			eligible := runnable(name)
			if s.NativeRun {
				eligible = s.accepts(name)
			}
			if scripts && !eligible {
				continue
			}
			files = append(files, SkillFile{name, int(f.UncompressedSize64), eligible})
		}
	}
	if !scripts {
		files = append(files, SkillFile{"SKILL.md", len(s.Body), false})
	}
	query = strings.ToLower(strings.TrimSpace(query))
	filtered := []SkillFile{}
	for _, f := range files {
		if strings.Contains(strings.ToLower(f.Name), query) {
			filtered = append(filtered, f)
		}
	}
	sort.Slice(filtered, func(i, j int) bool { return filtered[i].Name < filtered[j].Name })
	if offset < 0 || offset > len(filtered) {
		return nil, errors.New("无效的文件偏移量")
	}
	end := min(offset+limit, len(filtered))
	return map[string]any{"files": filtered[offset:end], "total": len(filtered), "next": end}, nil
}
func skillRead(dir string, s Skill, name string, offset int) (any, error) {
	var b *bundle
	if name != "" && name != "SKILL.md" {
		var e error
		b, e = readBundle(dir, s)
		if e != nil {
			return nil, e
		}
	}
	return bundleRead(s, b, name, offset)
}

func bundleRead(s Skill, b *bundle, name string, offset int) (any, error) {
	if name == "" {
		name = "SKILL.md"
	}
	if !safeName(name) {
		return nil, errors.New("无效的文件路径")
	}
	text := s.Body
	if name != "SKILL.md" {
		if b == nil {
			return nil, errors.New("技能包内没有该文件")
		}
		f := b.files[name]
		if f == nil {
			return nil, errors.New("找不到该文件，请先列出包内路径")
		}
		r, e := f.Open()
		if e != nil {
			return nil, e
		}
		defer r.Close()
		raw, e := io.ReadAll(io.LimitReader(r, maxZip+1))
		if e != nil || !utf8.Valid(raw) || bytes.IndexByte(raw, 0) >= 0 {
			return nil, errors.New("仅能阅读 UTF-8 文本文件")
		}
		text = string(raw)
	}
	if offset < 0 || offset > len(text) || offset < len(text) && !utf8.RuneStart(text[offset]) {
		return nil, errors.New("无效的字节偏移")
	}
	end := min(offset+24576, len(text))
	for end < len(text) && !utf8.RuneStart(text[end]) {
		end--
	}
	return map[string]any{"path": name, "content": text[offset:end], "total": len(text), "next": end}, nil
}
