"""Resolution-rule text shared by every forecast prompt."""

from __future__ import annotations

import textwrap


def resolution_rules(now_utc: str) -> str:
    return textwrap.dedent(
        f"""
        Resolution rules:
        - Current UTC time: {now_utc}.
        - Assume this question is still unresolved unless a cited source shows the resolution criteria are already met.
        - "Before [date]" and "by [date]" are forward-looking. Do not treat them as already failed just because the event has not happened yet.
        - Do not substitute 0.50 when evidence is thin. Say what is missing and keep the interval wide.
        """
    ).strip()


def continuous_prompt(
    *,
    kind: str,
    question_text: str,
    background: str,
    resolution: str,
    fine_print: str,
    research: str,
    unit: str,
    lower_message: str,
    upper_message: str,
    conditional_note: str,
) -> str:
    if kind == "date":
        formatting = textwrap.dedent(
            """
            - This is a date question. Write dates as YYYY-MM-DD, or YYYY-MM-DDTHH:MM:SSZ when the hour matters.
            - Percentile 10 is the earliest date and each later percentile is later.
            """
        ).strip()
        answer = textwrap.dedent(
            """
            Percentile 10: YYYY-MM-DD
            Percentile 20: YYYY-MM-DD
            Percentile 40: YYYY-MM-DD
            Percentile 50: YYYY-MM-DD
            Percentile 60: YYYY-MM-DD
            Percentile 80: YYYY-MM-DD
            Percentile 90: YYYY-MM-DD
            """
        ).strip()
    else:
        formatting = textwrap.dedent(
            f"""
            - Give numbers in these units: {unit or "infer the units from the question"}.
            - Never use scientific notation.
            - Percentile 10 is the lowest value and each later percentile is higher.
            """
        ).strip()
        answer = textwrap.dedent(
            """
            Percentile 10: XX
            Percentile 20: XX
            Percentile 40: XX
            Percentile 50: XX
            Percentile 60: XX
            Percentile 80: XX
            Percentile 90: XX
            """
        ).strip()
    return textwrap.dedent(
        f"""
        You are a professional forecaster interviewing for a job.

        Your interview question is:
        {question_text}

        Background:
        {background}

        {resolution}

        {fine_print}

        Your research assistant says:
        {research}

        {lower_message}
        {upper_message}

        Formatting instructions:
        {formatting}

        Before answering you write:
        (a) The time left until the outcome is known.
        (b) The outcome if nothing changed.
        (c) The outcome if the current trend continued.
        (d) The expectations of experts and markets.
        (e) A brief description of an unexpected scenario that results in a low outcome.
        (f) A brief description of an unexpected scenario that results in a high outcome.

        {conditional_note}
        Good forecasters set wide 90/10 intervals. Include the median (percentile 50), not only the tails.

        The last thing you write is your final answer as:
        "
        {answer}
        "
        """
    ).strip()
