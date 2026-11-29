"""Ask a Gemini model (via agy, no tools) to WRITE code. Usage: gemini_build.py <model> <prompt_file> <out_file>
The model answers with `=== FILE: <path> ===` blocks (or `=== REPLACEMENT: <name> ===`) ending in `=== END ===`."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "v1/backend/src"))
from sidequest import config  # noqa: E402
from sidequest.llm import LLM  # noqa: E402

model, prompt_file, out_file = sys.argv[1:4]
llm = LLM("agy", model, config.load())
text = llm.chat(
    "You are a senior React + TypeScript + Tailwind CSS v4 engineer with excellent visual taste. You write complete, "
    "compiling code. Follow the spec exactly, invent no props or imports that are not listed, and output ONLY the "
    "requested blocks in the exact format asked for: no commentary, no markdown fences around the blocks.",
    [{"role": "user", "content": Path(prompt_file).read_text()}],
    effort="high",
)
Path(out_file).write_text(text)
print(f"{model}: {len(text)} chars -> {out_file}")
