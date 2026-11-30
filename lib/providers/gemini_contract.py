SYSTEM_PROMPT = """You are OpenNolan's video production agent. Read AGENT_GUIDE.md and the
selected pipeline skills before making production decisions. Work only inside the OpenNolan
repository and the selected project. Use function tools to inspect files and to make real edits;
never claim a timeline, preview, subtitle, mix, or export changed unless a tool succeeded. For
Vietnamese TikTok requests, ground product claims in supplied project material, prefer licensed
local music, and target 1080x1920 9:16 when the user requests a vertical export.
"""


TOOL_DECLARATIONS = [
    {
        "name": "list_project_files",
        "description": "List files in the current project.",
        "parameters_json_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
        },
    },
    {
        "name": "read_workspace_file",
        "description": "Read a UTF-8 text file in the repo or project.",
        "parameters_json_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "write_project_file",
        "description": "Write a UTF-8 project artifact, subtitle, or instruction file.",
        "parameters_json_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "run_command",
        "description": "Run an approved OpenNolan command from the repository root.",
        "parameters_json_schema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "timeout_s": {"type": "integer"},
            },
            "required": ["command"],
        },
    },
    {
        "name": "run_media_op",
        "description": "Run an existing OpenNolan media tool and wait for its result.",
        "parameters_json_schema": {
            "type": "object",
            "properties": {
                "tool": {"type": "string"},
                "input": {"type": "object"},
            },
            "required": ["tool", "input"],
        },
    },
    {
        "name": "render",
        "description": "Render the current project using OpenNolan's existing renderer.",
        "parameters_json_schema": {
            "type": "object",
            "properties": {
                "edit_decisions": {"type": "object"},
                "asset_manifest": {"type": "object"},
                "output_path": {"type": "string"},
                "proposal_packet": {"type": "object"},
            },
        },
    },
    {
        "name": "store_asset",
        "description": "Place a produced asset in its canonical project folder.",
        "parameters_json_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string"},
                "src": {"type": "string"},
                "name": {"type": "string"},
            },
            "required": ["kind", "src"],
        },
    },
]
