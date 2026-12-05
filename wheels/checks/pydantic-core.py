import pydantic
import pydantic_core
from pydantic import BaseModel, ValidationError

assert pydantic_core.__version__ == "2.46.5", pydantic_core.__version__
assert pydantic.VERSION == "2.13.5", pydantic.VERSION


class Item(BaseModel):
    name: str
    count: int
    tags: list[str] = []


item = Item.model_validate({"name": "widget", "count": "3", "tags": ["a"]})
assert item.count == 3
assert Item.model_validate_json(item.model_dump_json()) == item
try:
    Item(name="widget", count="many")
except ValidationError as error:
    assert error.errors()[0]["type"] == "int_parsing"
else:
    raise AssertionError("invalid input validated")
validator = pydantic_core.SchemaValidator(pydantic_core.core_schema.int_schema(gt=0))
assert validator.validate_python("5") == 5
print("pydantic-core", pydantic_core.__version__, "ok")
