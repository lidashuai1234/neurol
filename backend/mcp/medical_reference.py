"""随版本发布的医疗参考资料。"""

import json
from pathlib import Path


MEDICAL_COLLECTION = "neurol_medical_v1"
REFERENCE_DOCS = {
    item["id"]: item
    for item in json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
}
