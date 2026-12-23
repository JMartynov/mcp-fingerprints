"""Regression tests for FastMcpAstVisitor.visit_Module (no F811 shadowing)."""

import ast

from mcp_fingerprints.ast_parser import parse_python_mcp_ast
from mcp_fingerprints.ast_parser.python import FastMcpAstVisitor


def test_visit_module_sets_context_and_discovers_pydantic_models() -> None:
    code = """
from pydantic import BaseModel

class SearchArgs(BaseModel):
    query: str
    limit: int = 10

def helper() -> str:
    \"\"\"Helper docstring.\"\"\"
    return "ok"
"""
    tree = ast.parse(code)
    visitor = FastMcpAstVisitor()
    visitor.visit(tree)

    assert visitor._current_module_body == tree.body
    assert visitor._current_module_node is tree
    assert "SearchArgs" in visitor.pydantic_models
    assert "query" in visitor.pydantic_models["SearchArgs"]["properties"]
    assert "limit" in visitor.pydantic_models["SearchArgs"]["properties"]
    assert visitor.pydantic_models["SearchArgs"]["required"] == ["query"]


def test_add_tool_extracts_function_docstring() -> None:
    code = """
def fetch_weather(city: str) -> str:
    \"\"\"Fetch current weather for a city.\"\"\"
    return city

mcp.add_tool(fetch_weather)
"""
    tools = parse_python_mcp_ast(code)
    assert len(tools) == 1
    assert tools[0]["name"] == "fetch_weather"
    assert tools[0]["description"] == "Fetch current weather for a city."


def test_visit_module_empty_module() -> None:
    tree = ast.parse("")
    visitor = FastMcpAstVisitor()
    visitor.visit(tree)

    assert visitor._current_module_body == []
    assert visitor._current_module_node is tree
    assert visitor.pydantic_models == {}
    assert visitor.extracted_tools == []


def test_visit_module_docstring_imports_and_nested_defs() -> None:
    code = '''
"""Module docstring."""
import os
from pydantic import BaseModel

class Outer:
    class InnerArgs(BaseModel):
        value: int

    def method(self):
        async def async_tool() -> None:
            """Async tool docstring."""
            return None
        server.add_tool(async_tool)
'''
    tree = ast.parse(code)
    visitor = FastMcpAstVisitor()
    visitor.visit(tree)

    assert visitor._current_module_body == tree.body
    assert visitor._current_module_node is tree
    assert len(visitor.extracted_tools) == 1
    assert visitor.extracted_tools[0]["name"] == "async_tool"
    assert visitor.extracted_tools[0]["description"] == "Async tool docstring."
