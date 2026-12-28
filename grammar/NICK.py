import sys
from scanner import Scanner
import errors

def main() -> None:
    args = sys.args[1:]     #args[0] is the script name so not needed
    if len(args) > 1:
     print("Usage: pyNICK [script]")   
     sys.exit(64)
    elif len(args) == 1:
       run_file(args[0])
    else:
       run_prompt()

def run_file(path: str) -> None:
   with open(path, encoding="utf-8") as f:
      run(f.read())
   if errors.had_error:
      sys.exit(65)
      

def run_prompt() -> None:
   while True:
      try:
         line = input("> ")
      except EOFError:
         break
      run(line)
      errors.had_error = False

def run(source: str) -> None:
   scanner = Scanner(source)
   tokens = scanner.scan_tokens()
   for token in tokens:
      print(token)


if __name__ == "__main__":
    main()
