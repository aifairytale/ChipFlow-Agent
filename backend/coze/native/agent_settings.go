package vo

type DSHPermissions struct {
	Sandbox  string `json:"sandbox,omitempty"`
	Approval string `json:"approval,omitempty"`

	// A nil allow list preserves older graphs. An explicit list controls the
	// DSH native tool registry. MCP tools are selected separately by server.
	Allow                     *[]string           `json:"allow,omitempty"`
	DisableTools              bool                `json:"disableTools,omitempty"`
	AdditionalWritableRoots   []string            `json:"additionalWritableRoots,omitempty"`
	SkillScripts              bool                `json:"skillScripts,omitempty"`
	NativeRun                 bool                `json:"nativeRun,omitempty"`
	MCP                       map[string][]string `json:"mcp,omitempty"`
	EnableRunInBackground     bool                `json:"enableRunInBackground,omitempty"`
	PromoteOnTimeout          bool                `json:"promoteOnTimeout,omitempty"`
	MaxActiveSubagents        int                 `json:"maxActiveSubagents,omitempty"`
	MaxDepth                  int                 `json:"maxDepth,omitempty"`
	MaxConcurrentJobsPerOwner int                 `json:"maxConcurrentJobsPerOwner,omitempty"`

	// Only old graphs carry these flags. Keep explicit denials when replaying them.
	LegacyWrite    *bool `json:"write,omitempty"`
	LegacyTerminal *bool `json:"terminal,omitempty"`
	LegacyEDA      *bool `json:"eda,omitempty"`
}

// ExternalAgentSettings stays optional so existing graphs run as independent tasks.
type ExternalAgentSettings struct {
	AllowWeb      bool            `json:"allowWeb,omitempty"`
	SystemPrompt  string          `json:"systemPrompt,omitempty"`
	Permissions   *DSHPermissions `json:"permissions,omitempty"`
	Profile       string          `json:"profile,omitempty"`
	Mode          string          `json:"mode,omitempty"`
	Group         string          `json:"group,omitempty"`
	GroupInput    string          `json:"groupInput,omitempty"`
	History       int             `json:"history,omitempty"`
	ExportHistory bool            `json:"exportHistory,omitempty"`
	Model         string          `json:"model,omitempty"`
	Effort        string          `json:"effort,omitempty"`
	ToolLimit     *int            `json:"toolLimit,omitempty"`
	Preset        string          `json:"preset,omitempty"`
}
