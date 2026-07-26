"""
WarmUp Trigger - India
Runs 15 minutes before Day2Email_India (1:30 AM UTC) at 1:15 AM UTC.
Keeps the function app warm so the main timer fires without cold-start delays.
"""

import logging

import azure.functions as func


def main(mytimer: func.TimerRequest) -> None:
    logging.info("WarmUp_India: Function app is warm and ready for Day2Email_India at 1:30 AM UTC.")
