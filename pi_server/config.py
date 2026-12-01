import os
from pathlib import Path

class Config:
    # TODO Move to security file
    FLASK_HOST = os.getenv("FLASK_HOST", "0.0.0.0")
    FLASK_PORT = int(os.getenv("FLASK_PORT", "5000"))
    API_KEY = os.getenv("PI_SERVER_API_KEY", "changeme")
    DHT_PIN = int(os.getenv("DHT_PIN", "5")) 
    PIR_PIN = int(os.getenv("PIR_PIN", "17"))
    FCM_SERVER_KEY = os.getenv("FCM_SERVER_KEY", "")
    CAMERA_RESOLUTION = (1640, 1232)
    CAMERA_FPS = int(os.getenv("CAMERA_FPS", "24"))
    SENSOR_READ_INTERVAL_SECONDS = float(os.getenv("SENSOR_READ_INTERVAL_SECONDS", "15"))
    MOTION_RESET_SECONDS = float(os.getenv("MOTION_RESET_SECONDS", "20"))
    RECORDINGS_DIR = Path(os.getenv("RECORDINGS_DIR", "changeme"))
    ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "*")

    @classmethod
    def validate(cls):
        if cls.API_KEY == "changeme":
            raise ValueError("Set PI_SERVER_API_KEY environment variable to a strong secret.")
        if cls.RECORDINGS_DIR == "changeme":
            raise ValueError("Set RECORDINGS_DIR environment variable to a valid directory.")


def get_config():
    return Config
