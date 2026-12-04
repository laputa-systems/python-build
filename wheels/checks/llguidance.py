import llguidance
from llguidance import LLMatcher, grammar_from

assert llguidance.__version__ == "1.9.1", llguidance.__version__
assert LLMatcher.validate_grammar(grammar_from("regex", r"[0-9]+(\.[0-9]+)?")) == ""
schema = {"type": "object", "properties": {"count": {"type": "integer"}}, "required": ["count"]}
assert LLMatcher.validate_grammar(LLMatcher.grammar_from_json_schema(schema)) == ""
assert LLMatcher.validate_grammar(grammar_from("lark", "start: (")) != ""
print("llguidance", llguidance.__version__, "ok")
