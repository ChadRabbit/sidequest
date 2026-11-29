"""Ask a Gemini model (via agy, no tools) to ACT AS ART DIRECTOR and deliver a design contract. Usage: gemini_art.py <model> <prompt_file> <out_file>"""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "v1/backend/src"))
from sidequest import config  # noqa: E402
from sidequest.llm import LLM  # noqa: E402

model, prompt_file, out_file = sys.argv[1:4]
llm = LLM("agy", model, config.load())
text = llm.chat(
    "You are a world-class art director and brand designer for developer tools. You DELIVER the design, you do not critique "
    "the brief. Be decisive and exact: hex values, px, font package names, copy, component props. Write it as a contract "
    "that builder engineers can implement without asking questions.",
    [{"role": "user", "content": Path(prompt_file).read_text()}],
    effort="high",
)
Path(out_file).write_text(text)
print(f"{model}: {len(text)} chars -> {out_file}")
