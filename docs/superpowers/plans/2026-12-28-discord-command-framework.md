# Discord Command Framework Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Simplify adding and removing Discord commands by registering them through `discord.ext.commands` while preserving the bot's current user-facing behavior.

**Architecture:** Change `AternosDiscordBot` from `discord.Client` to `commands.Bot` and declare the three existing commands as decorated callbacks. Keep the configured-channel gate and existing Aternos operation logic, with command parsing configured to retain case-insensitive matching and to ignore non-command or extra-argument messages. Disable the framework's default help command so only the three existing commands are registered.

**Tech Stack:** Python 3.11, `discord.py==2.7.1`, `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-28-discord-command-framework-design.md`

## Global Constraints

- Keep the `?` prefix and command names `hello`, `server_start`, and `server_stop`.
- Do not add a default help command.
- Retain the configured channel and ignore bot-authored messages and DMs.
- Preserve existing start/stop behavior, operation locking, and channel replies.
- Do not add dependencies; `discord.py` is already installed.
- Do not change Aternos client logic or its configuration.

## Review Focus

- Unknown commands and command text with extra arguments must not execute a server operation; cover with `test_unknown_and_extra_argument_messages_are_ignored`.
- Commands in a different channel must not execute; cover with `test_commands_are_ignored_outside_configured_channel`.
- Commands in DMs must not execute; cover with `test_commands_are_ignored_in_dms`.
- Bot-authored commands must not execute; cover with `test_bot_authored_commands_are_ignored`.
- Existing command spellings must remain case-insensitive and tolerate surrounding whitespace; cover with `test_commands_remain_case_insensitive_and_trim_whitespace`.

---

### Task 1: Register and test commands with discord.py

**Files:**
- Modify: `aternos_server_bot.py`
- Test: `tests/test_bot.py`

**Interfaces:**
- Consumes: `Config`, `start_and_wait`, `create_aternos_server`, and the current operation handlers in `aternos_server_bot.py`.
- Produces: `AternosDiscordBot(commands.Bot)` configured with the `?` prefix, case-insensitive commands, and `help_command=None`; registered command names `hello`, `server_start`, and `server_stop`.

- [ ] **Step 1: Write focused failing command tests**

In `tests/test_bot.py`, use the bot's message-processing path and assert:

- `test_bot_registers_expected_commands`: `set(bot.all_commands)` is exactly `{"hello", "server_start", "server_stop"}`.
- `test_commands_remain_case_insensitive_and_trim_whitespace`: processing `"  ?HELLO  "` sends exactly `"Hello Alice!"`.
- `test_unknown_and_extra_argument_messages_are_ignored`: processing `"?unknown"`, `"?hello extra"`, and `"?server_start extra"` sends no response and does not call `create_aternos_server`.
- `test_commands_are_ignored_outside_configured_channel`, `test_commands_are_ignored_in_dms`, and `test_bot_authored_commands_are_ignored`: processing `"?hello"` in each rejected context sends no response.

Adapt existing start, stop, timeout, failure, and operation-lock tests to use `commands.Context` callbacks; retain their current response and operation assertions.

- [ ] **Step 2: Run the focused tests and verify they fail**

Run: `python -m unittest tests.test_bot -v`
Expected: FAIL because the bot still uses manual `on_message` comparisons and does not register framework commands.

- [ ] **Step 3: Replace manual dispatch with `discord.ext.commands`**

Subclass `commands.Bot`, configure the `?` prefix, case-insensitive matching, and `help_command=None`, and register decorated callbacks named `hello`, `server_start`, and `server_stop`, each accepting `commands.Context`. Keep a shared configured-channel gate, preserve leading/trailing whitespace acceptance, and silently ignore unknown commands and messages with extra arguments. Retain the current operation lock and start/stop response behavior; do not move or alter Aternos client logic.

- [ ] **Step 4: Run the focused and complete test suites**

Run: `python -m unittest tests.test_bot -v`
Expected: PASS, including all command behavior and filtering tests.

Run: `python -m unittest discover -s tests -v`
Expected: PASS for bot and Aternos client tests.

- [ ] **Step 5: Commit the completed change**

```bash
git add aternos_server_bot.py tests/test_bot.py docs/superpowers/specs/2026-12-28-discord-command-framework-design.md docs/superpowers/plans/2026-12-28-discord-command-framework.md
git commit -m "refactor: use discord.py command framework" -m "Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>"
```
