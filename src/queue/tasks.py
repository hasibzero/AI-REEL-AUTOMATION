from enum import Enum
from dataclasses import dataclass
from typing import Dict, Any, Optional
import json


class JobType(str, Enum):
    SCRIPT = "script"
    GENERATE_IMAGES = "generate_images"
    GENERATE_TTS = "generate_tts"
    RENDER_VIDEO = "render_video"
    LOCALIZE = "localize"
    PUBLISH = "publish"


@dataclass
class PipelineJob:
    topic_id: str
    job_type: JobType
    payload: Dict[str, Any]
    priority: int = 0


# Job dependencies (linear pipeline)
JOB_CHAIN = [
    JobType.SCRIPT,
    JobType.GENERATE_IMAGES,
    JobType.GENERATE_TTS,
    JobType.RENDER_VIDEO,
    JobType.LOCALIZE,
    JobType.PUBLISH,
]

NEXT_JOB = {
    JobType.SCRIPT: [],
    JobType.GENERATE_IMAGES: [],
    JobType.GENERATE_TTS: [],
    JobType.RENDER_VIDEO: [],
    JobType.LOCALIZE: [],
    JobType.PUBLISH: [],
}


def create_job(topic_id: str, job_type: JobType, payload: Dict[str, Any], priority: int = 0) -> Dict:
    """Create a BullMQ-compatible job object"""
    return {
        "id": f"{topic_id}-{job_type.value}",
        "name": job_type.value,
        "data": {
            "topic_id": topic_id,
            "job_type": job_type.value,
            **payload
        },
        "opts": {
            "attempts": 3,
            "backoff": {
                "type": "exponential",
                "delay": 2000
            },
            "priority": priority
        }
    }