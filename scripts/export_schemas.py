import json

from app.config import ROOT
from app.models import Advice, CheckRequest, Report


def schemas():
    for name, model in (("input", CheckRequest), ("output", Report), ("judge", Advice)):
        data = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            **model.model_json_schema(),
        }
        yield ROOT / f"schemas/{name}.schema.json", data


if __name__ == "__main__":
    for path, data in schemas():
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
