"""Augment the pinned admin model page with the shared supplier editor."""
from pathlib import Path

ROOT = Path(__file__).parent


def provider_script():
    return (ROOT / "providers.js").read_text(encoding="utf8").replace(
        "/* cf-catalog */", (ROOT / "model-catalog.json").read_text(encoding="utf8")
    ).replace("/* cf-compatible */", (ROOT / "compatible-providers.json").read_text(encoding="utf8"))


def admin_script():
    script = provider_script()
    # Exclude the workspace resource type and React workflow UI.
    common = script[:script.index("/* workspace-only */")] + script[
        script.index("/* supplier-editor */"):script.index("/* workflow-only */")
    ]
    return "const cfAdmin=(()=>{\n" + (ROOT / "dialog.js").read_text(encoding="utf8") + "\n" + common + (
        ROOT / "admin-providers.js"
    ).read_text(encoding="utf8") + "\n})();"


def admin_page(original):
    if "const cfAdmin=" in original:
        raise ValueError("Expected an unpatched Coze administration page")
    start = original.index("function renderModelManagement(payload)")
    end = original.index("}).join('')}", original.index("}).join('')}", start)+1)
    body = original[start:end]

    def patch(before, after):
        nonlocal body
        if body.count(before) != 1:
            raise ValueError("Unexpected admin model template: " + before)
        body = body.replace(before, after)

    patch("const icon = p.icon_url || p.icon_uri || '';", "const icon = cfAdmin.escape(cfAdmin.icon(p));")
    button_start = body.index('<button onclick="openAddModelModalWithProvider(this)"')
    button_end = body.index('</button>', button_start) + len('</button>')
    button = body[button_start:button_end]
    patch(button, '<div class="cf-admin-actions">${cfAdmin.controls(p,models)}${cfAdmin.supplierFor(p) ? "" : `' + button + '`}</div>')
    for expr in ("modelName", "baseUrl || '-'", "conn.model || '-'", "apiKeyMasked"):
        patch("${" + expr + "}", "${cfAdmin.escape(" + expr + ")}")
    script=admin_script()
    if "</script" in script.lower():
        raise ValueError("Unexpected script closing tag")
    page = original[:start]+body+original[end:]
    # Native admin create/delete also change the workflow's list. Initial page
    # loads and read-only inspections should not trigger a cross-tab refresh.
    refresh = "await loadModelManagementPage();"
    if page.count(refresh) != 2:
        raise ValueError("Unexpected admin model mutation handlers")
    page = page.replace(refresh, "cfAdmin.notifyModelsChanged(); " + refresh)
    styles = """
    <style>
      .cf-admin-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
      .cf-admin-config{border:1px solid #3498db;background:white;color:#2477ad;padding:7px 12px;border-radius:6px;font-size:12px;cursor:pointer}
      .cf-admin-config:last-child{background:#3498db;color:white}
      .cf-admin-config:hover{filter:brightness(.96)}
      dialog.cf-skills{margin:auto;color:#272b40;background:#fff;line-height:1.45;font-family:inherit}
      dialog.cf-skills button,dialog.cf-skills input{font:inherit}
      dialog.cf-skills input{box-sizing:border-box}
      dialog.cf-skills h3,dialog.cf-skills strong,dialog.cf-skills header{color:#1e2336}
      dialog.cf-skills small{font-size:12px}
      dialog.cf-skills .coz-fg-hglt-red{color:#d44343}
    </style>
    """
    return page.replace("</head>",styles+"</head>",1).replace("</body>","<script>\n"+script+"\n</script>\n</body>",1)
