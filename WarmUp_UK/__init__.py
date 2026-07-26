"""
WarmUp Trigger - UK
Runs 15 minutes before Day2Email_UK (7:00 AM UTC) at 6:45 AM UTC.
Keeps the function app warm so the main timer fires without cold-start delays.
"""

import logging

import azure.functions as func


def main(mytimer: func.TimerRequest) -> None:
    logging.info("WarmUp_UK: Function app is warm and ready for Day2Email_UK at 7:00 AM UTC.")
