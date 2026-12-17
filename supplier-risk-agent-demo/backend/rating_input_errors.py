from copy import deepcopy


def rating_failure_detail(result: dict, fallback: str) -> dict | str:
    if result.get("error_code") == "RATING_INPUT_INVALID" and result.get("input_errors"):
        return {"code": "RATING_INPUT_INVALID", "message": result.get("error", fallback),
            "input_errors": deepcopy(result["input_errors"])}
    return result.get("error", fallback)
