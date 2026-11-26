import ast
import operator

MAX_LEN = 200
MAX_EXP = 100

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def evaluar(expresion: str) -> int | float:
    """Evalúa una expresión aritmética de forma segura."""
    expr = expresion.strip().replace("×", "*").replace("÷", "/").replace("^", "**").replace(",", ".")
    if not expr or len(expr) > MAX_LEN:
        raise ValueError("Expresión vacía o demasiado larga")
    try:
        arbol = ast.parse(expr, mode="eval")
    except SyntaxError:
        raise ValueError("Expresión inválida")
    try:
        resultado = _eval(arbol.body)
    except ZeroDivisionError:
        raise ValueError("División por cero")
    except OverflowError:
        raise ValueError("Resultado demasiado grande")
    return _normalizar(resultado)


def _eval(nodo: ast.AST) -> int | float:
    if isinstance(nodo, ast.Constant) and type(nodo.value) in (int, float):
        return nodo.value
    if isinstance(nodo, ast.BinOp) and type(nodo.op) in _BIN_OPS:
        izq, der = _eval(nodo.left), _eval(nodo.right)
        if isinstance(nodo.op, ast.Pow) and abs(der) > MAX_EXP:
            raise ValueError(f"Exponente máximo permitido: {MAX_EXP}")
        return _BIN_OPS[type(nodo.op)](izq, der)
    if isinstance(nodo, ast.UnaryOp) and type(nodo.op) in _UNARY_OPS:
        return _UNARY_OPS[type(nodo.op)](_eval(nodo.operand))
    raise ValueError("Expresión no permitida")


def _normalizar(valor: int | float) -> int | float:
    if isinstance(valor, complex):
        raise ValueError("Resultado no real")
    if isinstance(valor, float):
        valor = round(valor, 10)
        if valor.is_integer():
            return int(valor)
    return valor
