from importlib.metadata import version

from cohere_melody import PyFilter, parse_truncated_vision_generation, render_cmd3

assert version("cohere-melody") == "0.15.3", version("cohere-melody")
prompt = render_cmd3({"messages": [{"role": "user", "content": [{"type": "text", "text": "Hello!"}]}]})
assert "USER" in prompt and "Hello!" in prompt, prompt
stream = PyFilter.cmd3()
thinking = stream.write_decoded("<|START_THINKING|>plan")
assert thinking.reasoning == "plan" and thinking.content is None, thinking.reasoning
answer = stream.write_decoded("<|END_THINKING|><|START_RESPONSE|>Answer")
assert "Answer" in answer.content, answer.content
calls = PyFilter.cmd5().process_full_text(
    '<cofl:tool_calls><cofl:tool_call id="0" name="search">'
    '<cofl:value name="q" type="raw">hello</cofl:value>'
    "</cofl:tool_call></cofl:tool_calls>"
).tool_calls
assert [(call.name, call.arguments) for call in calls] == [("search", '{"q": "hello"}')], calls
segments = parse_truncated_vision_generation("before\n\n[visual_element]\ntype: table\nbbox: 1,2,3")["segments"]
assert segments[0]["text"] == "before" and segments[1]["element"]["type"] == "table", segments
print("cohere-melody", version("cohere-melody"), "ok")
