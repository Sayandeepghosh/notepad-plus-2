"""Supported languages: file names, lexers and comment syntax."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

from PyQt6 import Qsci

from .powershell import PowerShellLexer

PLAIN = "Normal text"


def _keyword_lexer(words: str) -> Callable:
    """A C-style lexer with another language's keywords."""
    class KeywordLexer(Qsci.QsciLexerCPP):
        def keywords(self, group):
            return words if group == 1 else None

    return KeywordLexer


_GO = ("break case chan const continue default defer else fallthrough for func go goto if "
       "import interface map package range return select struct switch type var nil true "
       "false iota string int int8 int16 int32 int64 uint byte rune float32 float64 bool error any")
_RUST = ("as async await break const continue crate dyn else enum extern false fn for if impl "
         "in let loop match mod move mut pub ref return self Self static struct super trait "
         "true type unsafe use where while i8 i16 i32 i64 u8 u16 u32 u64 usize isize f32 f64 "
         "bool char str String Vec Option Result")
_TS = ("abstract any as async await boolean break case catch class const continue debugger "
       "declare default delete do else enum export extends false finally for from function "
       "get if implements import in instanceof interface keyof let namespace never new null "
       "number object of private protected public readonly return set static string super "
       "switch this throw true try type typeof undefined unknown var void while with yield")


@dataclass(frozen=True)
class Language:
    name: str
    lexer: Callable | None
    extensions: tuple[str, ...] = ()
    comment: tuple[str, str] | None = None
    filenames: tuple[str, ...] = ()


def _lang(name, lexer, extensions="", comment=None, filenames=""):
    if isinstance(comment, str):
        comment = (comment, "")
    return Language(name, lexer, tuple(extensions.split()), comment, tuple(filenames.split()))


LANGUAGES: dict[str, Language] = {
    language.name: language
    for language in (
        _lang(PLAIN, None, "txt log"),
        _lang("Batch", Qsci.QsciLexerBatch, "bat cmd", "REM"),
        _lang("C", Qsci.QsciLexerCPP, "c h", "//"),
        _lang("C++", Qsci.QsciLexerCPP, "cpp cxx cc hpp hxx", "//"),
        _lang("C#", Qsci.QsciLexerCSharp, "cs", "//"),
        _lang("CMake", Qsci.QsciLexerCMake, "cmake", "#", "cmakelists.txt"),
        _lang("CSS", Qsci.QsciLexerCSS, "css scss less", ("/*", "*/")),
        _lang("CSV", None, "csv tsv"),
        _lang("Diff", Qsci.QsciLexerDiff, "diff patch"),
        _lang("Go", _keyword_lexer(_GO), "go", "//"),
        _lang("HTML", Qsci.QsciLexerHTML, "html htm php vue svelte", ("<!--", "-->")),
        _lang("INI", Qsci.QsciLexerProperties, "ini cfg conf properties", ";", ".editorconfig .env"),
        _lang("Java", Qsci.QsciLexerJava, "java", "//"),
        _lang("JavaScript", Qsci.QsciLexerJavaScript, "js mjs cjs jsx", "//"),
        _lang("JSON", Qsci.QsciLexerJSON, "json jsonc"),
        _lang("Lua", Qsci.QsciLexerLua, "lua", "--"),
        _lang("Makefile", Qsci.QsciLexerMakefile, "mk mak", "#", "makefile gnumakefile"),
        _lang("Markdown", Qsci.QsciLexerMarkdown, "md markdown"),
        _lang("Perl", Qsci.QsciLexerPerl, "pl pm", "#"),
        _lang("PowerShell", PowerShellLexer, "ps1 psm1 psd1", "#"),
        _lang("Python", Qsci.QsciLexerPython, "py pyw pyi", "#"),
        _lang("Ruby", Qsci.QsciLexerRuby, "rb", "#", "gemfile rakefile"),
        _lang("Rust", _keyword_lexer(_RUST), "rs", "//"),
        _lang("Shell", Qsci.QsciLexerBash, "sh bash zsh", "#", ".bashrc .profile"),
        _lang("SQL", Qsci.QsciLexerSQL, "sql", "--"),
        _lang("TOML", Qsci.QsciLexerProperties, "toml", "#"),
        _lang("TypeScript", _keyword_lexer(_TS), "ts tsx", "//"),
        _lang("XML", Qsci.QsciLexerXML, "xml xaml svg csproj vcxproj plist", ("<!--", "-->")),
        _lang("YAML", Qsci.QsciLexerYAML, "yml yaml", "#"),
    )
}


def detect(path: str | None, first_line: str = "") -> str:
    if path:
        name = os.path.basename(path).lower()
        extension = name.rsplit(".", 1)[-1] if "." in name else ""
        for language in LANGUAGES.values():
            if name in language.filenames:
                return language.name
        for language in LANGUAGES.values():
            if extension in language.extensions:
                return language.name
    if first_line.startswith("#!"):
        for word, language in (("python", "Python"), ("node", "JavaScript"),
                               ("ruby", "Ruby"), ("perl", "Perl"), ("sh", "Shell")):
            if word in first_line:
                return language
    if first_line.startswith("<?xml"):
        return "XML"
    return PLAIN
