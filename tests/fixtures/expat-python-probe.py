import io
import json
import pyexpat
import xml.etree.ElementTree as etree

result = {}
parser = pyexpat.ParserCreate()
events = []

def start(name, attributes):
    context = parser.GetInputContext()
    events.append([name, attributes, context.decode() if context is not None else None])

parser.StartElementHandler = start
parser.ParseFile(io.BytesIO(b'<root><child key="value"/></root>'))
result['parse_file'] = events

parser = pyexpat.ParserCreate()
def fail(name, attributes):
    raise ValueError('callback stopped')
parser.StartElementHandler = fail
try:
    parser.Parse(b'<root/>', True)
except ValueError as error:
    result['callback_error'] = [type(error).__name__, str(error)]

parser = pyexpat.ParserCreate()
try:
    parser.Parse(b'<root>', True)
except pyexpat.ExpatError as error:
    result['syntax_error'] = [type(error).__name__, str(error)]

root = etree.fromstring('<root><child key="value">text</child></root>')
result['element_tree'] = [root.tag, root[0].tag, root[0].attrib, root[0].text]
print(json.dumps(result, sort_keys=True))
