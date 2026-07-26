"""
WarmUp Trigger - US
Runs 15 minutes before Day2Email_US (3:00 PM UTC) at 2:45 PM UTC.
Keeps the function app warm so the main timer fires without cold-start delays.
"""

import logging

import azure.functions as func


def main(mytimer: func.TimerRequest) -> None:
    logging.info("WarmUp_US: Function app is warm and ready for Day2Email_US at 3:00 PM UTC.")
