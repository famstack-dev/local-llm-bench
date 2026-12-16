"""
Thinking-mode management for Qwen3.5 chat templates.

Qwen3.5 thinks by default: its chat template lets the model fill a hidden
<think> block, which burns tokens and distorts benchmarks. Disabling it means
patching the template file of the model. The original is always backed up
first, and the caller must restore it on every exit path.

Template locations per backend:
  LM Studio: ~/.lmstudio/models/<model>/chat_template.jinja
  oMLX:      ~/.omlx/models/<model>/chat_template.jinja
"""

import os
import shutil
import sys

MODEL_DIRS = {
    "lmstudio": os.path.expanduser("~/.lmstudio/models"),
    "openai":   os.path.expanduser("~/.omlx/models"),
}
THINK_OFF_LINE = "    {{- '<think>\\n\\n</think>\\n\\n' }}"
THINK_ON_TAIL = """{%- if add_generation_prompt %}
    {{- '<|im_start|>assistant\\n' }}
{%- endif %}"""
THINK_OFF_TAIL = """{%- if add_generation_prompt %}
    {{- '<|im_start|>assistant\\n' }}
    {{- '<think>\\n\\n</think>\\n\\n' }}
{%- endif %}"""


def find_chat_template(backend, model):
    """
    Resolve the chat_template.jinja path for a given backend and model.

    Models are stored as:
      <model_dir>/<model>/chat_template.jinja

    where <model> is the --model value (e.g. mlx-community/Qwen3.5-35B-A3B-4bit).
    """
    model_dir = MODEL_DIRS.get(backend)
    if not model_dir:
        return None
    template = os.path.join(model_dir, model, "chat_template.jinja")
    if os.path.exists(template):
        return template
    return None


def _thinking_is_off(template_path):
    """Check if the template already has thinking disabled."""
    with open(template_path) as f:
        return THINK_OFF_LINE in f.read()


def disable_thinking(template_path):
    """
    Back up the chat template and patch it to disable thinking.

    Returns the backup path, or None if thinking was already off.
    """
    if not os.path.exists(template_path):
        print(f"  Warning: --no-think ignored, template not found: {template_path}", file=sys.stderr)
        return None

    if _thinking_is_off(template_path):
        print("  Thinking is already OFF in the template.")
        return None

    # Back up the original: this is the file we MUST restore
    backup_path = template_path + ".bench-backup"
    shutil.copy2(template_path, backup_path)

    # Patch: inject pre-closed <think> block
    with open(template_path) as f:
        text = f.read()
    text = text.replace(THINK_ON_TAIL, THINK_OFF_TAIL)
    with open(template_path, "w") as f:
        f.write(text)

    if not _thinking_is_off(template_path):
        # Restore immediately if patch failed
        shutil.copy2(backup_path, template_path)
        os.remove(backup_path)
        print("  Error: Failed to patch thinking template.", file=sys.stderr)
        sys.exit(1)

    print("  Thinking disabled in template (backup saved).")
    return backup_path


def restore_thinking(template_path, backup_path):
    """Restore the original chat template from backup."""
    if backup_path and os.path.exists(backup_path):
        shutil.copy2(backup_path, template_path)
        os.remove(backup_path)
        print("\n  Template restored to original state.")
