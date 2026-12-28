from typing import Any

import errors
from tokens import Token
from token_type import TokenType

class Scanner:
    def __init__(self,source: str) -> None:
        self.source = source
        self.tokens: list[Token] = []
        self.start = 0
        self.current = 0
        self.line = 1

    def scan_tokens(self) -> list[Token]:
        while not self.is_at_end():
            # We are at the beginning of the next lexeme.
            self.start = self.current
            self.scan_token()
        self.tokens.append(Token(TokenType.EOF, "", None, self.line))
        return self.tokens

    def scan_token(self) -> None:
        c = self.advance()
        match c:
            case "(": 
                self.add_token(TokenType.LEFT_PAREN)
            case ")": 
                self.add_token(TokenType.RIGHT_PAREN)
            case "{": 
                self.add_token(TokenType.LEFT_BRACE)
            case "}": 
                self.add_token(TokenType.RIGHT_BRACE)
            case ",": 
                self.add_token(TokenType.COMMA)
            case ".": 
                self.add_token(TokenType.DOT)
            case "-": 
                self.add_token(TokenType.MINUS)
            case "+": 
                self.add_token(TokenType.PLUS)
            case ";": 
                self.add_token(TokenType.SEMICOLON)
            case "*": 
                self.add_token(TokenType.STAR)
            case "!":
                self.add_token(TokenType.BANG_EQUAL if self.match("=") else TokenType.BANG)
            case "=":
                self.add_token(TokenType.EQUAL_EQUAL if self.match("=") else TokenType.EQUAL)
            case "<":
                self.add_token(TokenType.LESS_EQUAL if self.match("=") else TokenType.LESS)
            case ">":
                self.add_token(TokenType.GREATER_EQUAL if self.match("=") else TokenType.GREATER)
            case "/":
                if self.match("/"):
                    # A comment goes until end of line
                    while self.peek() != "\n" and not self.is_at_end():
                        self.advance()
                else:
                    self.add_token(TokenType.SLASH)
            case " " | "\r" | "\t":
                pass  
            case "\n":
                self.line += 1
            case "_": 
                errors.error(self.line,"Unexpected Character")

    def advance(self) -> str:
        c = self.source[self.current]
        self.current += 1
        return c
    
    def add_token(self, type_: TokenType, literal: Any = None) -> None:
        text = self.source[self.start:self.current]
        self.tokens.append(Token(type_, text, literal, self.line))

    def match(self,expected: str) -> bool:
        if self.is_at_end():
            return False
        if self.source[self.current] != expected:
            return False
        self.current += 1
        return True

    def peek(self) -> str:
        if self.is_at_end():
            return "\0"
        return self.source[self.current]
    
    def is_at_end(self) -> bool:
        return self.current >= len(self.source)
    
