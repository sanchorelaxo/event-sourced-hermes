#!/usr/bin/env bash
# install.sh — automate installation of Event-Sourced Hermes
#
# Assumes: Python 3.12+ and Hermes Agent are already installed.
# Idempotent — safe to run multiple times.
#
# Usage:
#   chmod +x install.sh
#   ./install.sh           # full install + tests
#   ./install.sh --no-test # skip test run

set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BOLD='\033[1m'
NC='\033[0m'

say()   { echo -e "${GREEN}==>${NC} ${BOLD}$*${NC}"; }
warn()  { echo -e "${YELLOW}==>${NC} $*"; }
err()   { echo -e "${RED}==>${NC} $*"; exit 1; }

NO_TEST=false
if [[ "${1:-}" == "--no-test" ]]; then
    NO_TEST=true
fi

# ── Locate project root ─────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# Require the script lives in the project root
if [[ ! -f "$SCRIPT_DIR/src/esg_store.py" ]]; then
    err "install.sh must be run from the event-sourced-hermes project root.\n  Found: $SCRIPT_DIR"
fi

PROJECT_ROOT="$SCRIPT_DIR"
say "Project root: $PROJECT_ROOT"

# ── Python version check ───────────────────────────────────────────────
PYTHON="python3"
PYVER=$("$PYTHON" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
PYMAJOR=$("$PYTHON" -c 'import sys; print(sys.version_info.major)')
PYMINOR=$("$PYTHON" -c 'import sys; print(sys.version_info.minor)')
if (( PYMAJOR < 3 || (PYMAJOR == 3 && PYMINOR < 12) )); then
    err "Python 3.12+ required. Found: $PYVER"
fi
say "Python $PYVER ✓"

# ── Step 1: Install Python dependencies ─────────────────────────────────
say "Installing Python dependencies..."

pip_deps=(fastmcp pytest pyyaml)
for dep in "${pip_deps[@]}"; do
    if "$PYTHON" -c "import ${dep//-/_}" 2>/dev/null; then
        warn "  $dep already installed, skipping"
    else
        say "  pip install $dep"
        pip install "$dep"
    fi
done

# ── Step 2: Register MCP server ─────────────────────────────────────────
say "Registering ESG MCP server..."

MCP_SERVER_CMD="$PYTHON $PROJECT_ROOT/src/esg_server.py"

if hermes mcp list 2>/dev/null | grep -q "^[[:space:]]*esg[[:space:]]"; then
    warn "  ESG MCP server already registered, removing and re-adding..."
    hermes mcp remove esg 2>/dev/null || true
fi

hermes mcp add esg --command "$MCP_SERVER_CMD"
say "  Registered: hermes mcp add esg"

# ── Step 3: Test MCP server ────────────────────────────────────────────
say "Testing MCP server..."
if hermes mcp test esg 2>&1; then
    say "  MCP server test passed ✓"
else
    err "  MCP server test failed — check 'hermes mcp test esg' for details"
fi

# ── Step 4: Install the auto-logging plugin ─────────────────────────────
say "Installing esg_session plugin..."

PLUGIN_SRC="$PROJECT_ROOT/plugins/esg_session"
PLUGIN_DST="$HOME/.hermes/plugins/esg_session"

if [[ ! -d "$PLUGIN_SRC" ]]; then
    err "Plugin source not found: $PLUGIN_SRC"
fi

if [[ -d "$PLUGIN_DST" ]]; then
    warn "  Plugin already installed, replacing..."
    rm -rf "$PLUGIN_DST"
fi

cp -r "$PLUGIN_SRC" "$PLUGIN_DST"
say "  Installed to $PLUGIN_DST"

# ── Step 5: Configure plugin in Hermes config ───────────────────────────
say "Checking Hermes config for esg plugin..."

CONFIG_FILE="$HOME/.hermes/config.yaml"

add_config_block() {
    # Add esg config if not present. Appends to end of file.
    say "  Adding esg config block to $CONFIG_FILE"
    cat >> "$CONFIG_FILE" <<'YAML'

# ── Event-Sourced Graph (auto-logging) ────────────────────────────────
esg:
  enabled: true
  graph_name: "default"
YAML
}

if [[ ! -f "$CONFIG_FILE" ]]; then
    # No config exists — create one with just the esg block
    say "  No config.yaml found, creating..."
    mkdir -p "$(dirname "$CONFIG_FILE")"
    add_config_block
else
    if grep -q "^[[:space:]]*enabled:" <(grep -A10 "^esg:" "$CONFIG_FILE" 2>/dev/null) 2>/dev/null; then
        warn "  esg config block already present, skipping"
    else
        add_config_block
    fi
fi

# ── Step 6: Verify skills ──────────────────────────────────────────────
say "Verifying skills..."

SKILLS_DIR="$HOME/.hermes/skills/esg"
REQUIRED_SKILLS=(
    "SKILL.md"           # esg (core)
    "fork-diff/SKILL.md"
    "replay/SKILL.md"
    "audit/SKILL.md"
    "coordination/SKILL.md"
    "model-comparison/SKILL.md"
)

MISSING=()
for skill in "${REQUIRED_SKILLS[@]}"; do
    if [[ ! -f "$SKILLS_DIR/$skill" ]]; then
        MISSING+=("$skill")
    fi
done

if (( ${#MISSING[@]} > 0 )); then
    warn "  Missing skills:"
    for m in "${MISSING[@]}"; do
        warn "    - $SKILLS_DIR/$m"
    done
    warn "  Skills must be deployed to $SKILLS_DIR before use."
    warn "  They are managed separately — see event-sourced-hermes-plan.md."
else
    say "  All skills present ✓"
fi

# ── Step 7: Run tests ──────────────────────────────────────────────────
if $NO_TEST; then
    say "Skipping tests (--no-test)"
else
    say "Running test suite..."
    cd "$PROJECT_ROOT"
    if "$PYTHON" -m pytest tests/ -v; then
        say "All tests passed ✓"
    else
        err "Tests failed — review output above"
    fi
fi

# ── Done ────────────────────────────────────────────────────────────────
say ""
say "═══════════════════════════════════════════════════════════════"
say "  Event-Sourced Hermes installed successfully!"
say "═══════════════════════════════════════════════════════════════"
say ""
say "  What was set up:"
say "    • fastmcp, pytest, pyyaml — Python deps"
say "    • esg MCP server — registered with Hermes"
say "    • esg_session plugin — auto-logs every turn"
say "    • config.yaml — esg block added"
say ""
say "  Next steps:"
say "    1. Restart Hermes Agent to pick up the plugin"
say "    2. Verify auto-logging: start a session, check $PROJECT_ROOT/data/"
say "    3. Try: hermes mcp call esg graph_events ..."
say ""
