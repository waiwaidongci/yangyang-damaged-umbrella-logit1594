"""Input contract for 失物雨具拆件配套分流."""
from pydantic import BaseModel, ConfigDict, Field


SLUG = 'yangyang-damaged-umbrella-logit'
TITLE = '失物雨具拆件配套分流'
METHOD = '带交互项的 Logistic 拆件分类'
TEAM = '白榆公交失物中心四人雨具修理点'
WORKFLOW = '雨具进入期满修理批后，志愿者量取伞骨和扣件。按断骨条数分拣会把可配件修复的伞误拆，候修筐和拆件筐反复搬运，拆出的骨和扣也缺少规格交接。'
DOWNSTREAM = '把历史拆件实绩训练得到的概率、兼容件规格及实物复核项发给拆件工位，按待补规格和可用工位数排班。'
RESOURCE = 'umbrella-intakes'
SAMPLE_FILE = 'baiyu-umbrella-intakes-U14.csv'
MIN_ROWS = 35


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    frame_family: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    broken_ribs: int = Field(ge=0, le=10)
    matching_spares: int = Field(ge=0, le=10)
    latch_fit_pct: float = Field(ge=0, le=100)
    hinge_slack_mm: float = Field(ge=0, le=8)
    matched_requests: int = Field(ge=0, le=20)
    salvage_parts: int = Field(ge=0, le=20)
    observed: int = Field(ge=0, le=1)
    was_donor: int = Field(ge=0, le=1)


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    donor_threshold: float = Field(0.55, ge=0.3, le=0.8)


def normalize(rows):
    identifiers = {row["id"] for row in rows}
    if len(identifiers) != len(rows):
        raise ValueError("Observation IDs must be unique within a batch.")
    return rows
