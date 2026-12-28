import sys

had_error = False

def error(line: int, message: str) -> None:
    report(line,"",message)

def report(line: int,where: int, message: str) -> None:
    global had_error
    print(f"[line {line}] Error{where}: {message}", file=sys.stderr)
    had_error = True