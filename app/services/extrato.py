"""Leitura de extratos bancários (OFX e CSV) para importar lançamentos.

Não grava nada: só transforma o arquivo em linhas {data, descricao, valor, fitid}.
Valor positivo = entrada (receita); negativo = saída (despesa).
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

MAX_BYTES = 2 * 1024 * 1024
MAX_LINHAS = 1000


class ExtratoInvalido(ValueError):
    pass


def _texto(conteudo: bytes) -> str:
    if len(conteudo) > MAX_BYTES:
        raise ExtratoInvalido("Arquivo grande demais (máximo 2 MB).")
    for cod in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return conteudo.decode(cod)
        except UnicodeDecodeError:
            continue
    raise ExtratoInvalido("Não foi possível ler o arquivo.")


def _valor(txt: str) -> Decimal:
    t = (txt or "").strip().replace("R$", "").replace(" ", "").replace(" ", "")
    negativo = t.startswith("-") or t.endswith("-") or (t.startswith("(") and t.endswith(")"))
    t = t.strip("-()+")
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        t = t.replace(",", ".")
    try:
        v = Decimal(t)
    except InvalidOperation as exc:
        raise ValueError(txt) from exc
    return -v if negativo else v


def _data(txt: str) -> date:
    t = (txt or "").strip()
    m = re.match(r"^(\d{4})(\d{2})(\d{2})", t)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(t[:10], fmt).date()
        except ValueError:
            continue
    raise ValueError(txt)


def _limpar(desc: str) -> str:
    return re.sub(r"\s+", " ", (desc or "").strip())[:180] or "Lançamento importado"


def chave(conta_id: int, linha: dict) -> str:
    """Identidade de uma linha para não importar duas vezes."""
    base = linha.get("fitid") or f"{linha['data']}|{linha['valor']}|{linha['descricao'].lower()}"
    return hashlib.sha256(f"{conta_id}|{base}".encode()).hexdigest()[:40]


def ler_ofx(texto: str) -> list[dict]:
    linhas = []
    for bloco in re.findall(r"<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>)|(?=</BANKTRANLIST>))", texto, re.S | re.I):
        def campo(nome):
            m = re.search(rf"<{nome}>([^<\r\n]*)", bloco, re.I)
            return m.group(1).strip() if m else ""
        try:
            valor = _valor(campo("TRNAMT"))
            data = _data(campo("DTPOSTED"))
        except ValueError:
            continue
        desc = campo("MEMO") or campo("NAME") or campo("PAYEE")
        if campo("NAME") and campo("MEMO") and campo("NAME").lower() not in campo("MEMO").lower():
            desc = f"{campo('NAME')} - {campo('MEMO')}"
        if valor == 0:
            continue
        linhas.append({"data": data, "descricao": _limpar(desc), "valor": valor, "fitid": campo("FITID")[:80]})
    return linhas


_COL_DATA = ("data", "date", "dt", "data lançamento", "data lancamento", "data movimento")
_COL_DESC = ("descrição", "descricao", "histórico", "historico", "lançamento", "lancamento", "description", "memo", "título", "titulo", "estabelecimento")
_COL_VALOR = ("valor", "valor (r$)", "amount", "quantia", "montante")
_COL_CRED = ("crédito", "credito", "entrada", "entradas")
_COL_DEB = ("débito", "debito", "saída", "saida", "saídas", "saidas")


def _achar(cab: list[str], nomes) -> int | None:
    for i, c in enumerate(cab):
        if c in nomes:
            return i
    for i, c in enumerate(cab):
        if any(c.startswith(n) for n in nomes):
            return i
    return None


def ler_csv(texto: str) -> list[dict]:
    amostra = texto[:4096]
    sep = ";" if amostra.count(";") >= amostra.count(",") else ","
    if "\t" in amostra and amostra.count("\t") > amostra.count(sep):
        sep = "\t"
    leitor = list(csv.reader(io.StringIO(texto), delimiter=sep))
    inicio = None
    for i, row in enumerate(leitor[:30]):
        cab = [c.strip().lower() for c in row]
        if _achar(cab, _COL_DATA) is not None and (_achar(cab, _COL_VALOR) is not None or _achar(cab, _COL_CRED) is not None):
            inicio = i
            break
    if inicio is None:
        raise ExtratoInvalido("Não encontrei as colunas de data e valor no CSV. Ele precisa ter um cabeçalho com Data, Descrição e Valor.")
    cab = [c.strip().lower() for c in leitor[inicio]]
    i_data, i_desc, i_val = _achar(cab, _COL_DATA), _achar(cab, _COL_DESC), _achar(cab, _COL_VALOR)
    i_cred, i_deb = _achar(cab, _COL_CRED), _achar(cab, _COL_DEB)
    linhas = []
    for row in leitor[inicio + 1:]:
        if not row or all(not c.strip() for c in row):
            continue
        try:
            data = _data(row[i_data])
            if i_val is not None and i_val < len(row) and row[i_val].strip():
                valor = _valor(row[i_val])
            else:
                cred = _valor(row[i_cred]) if i_cred is not None and i_cred < len(row) and row[i_cred].strip() else Decimal(0)
                deb = _valor(row[i_deb]) if i_deb is not None and i_deb < len(row) and row[i_deb].strip() else Decimal(0)
                valor = abs(cred) - abs(deb)
        except (ValueError, IndexError):
            continue
        desc = row[i_desc] if i_desc is not None and i_desc < len(row) else ""
        if valor == 0 or "saldo" in desc.lower()[:12]:
            continue
        linhas.append({"data": data, "descricao": _limpar(desc), "valor": valor, "fitid": ""})
    return linhas


def ler_extrato(nome_arquivo: str, conteudo: bytes) -> list[dict]:
    texto = _texto(conteudo)
    nome = (nome_arquivo or "").lower()
    if nome.endswith((".ofx", ".qfx")) or "<OFX>" in texto.upper()[:5000]:
        linhas = ler_ofx(texto)
    elif nome.endswith((".csv", ".txt")):
        linhas = ler_csv(texto)
    else:
        raise ExtratoInvalido("Envie o extrato em OFX ou CSV (o banco oferece esses formatos na área de extrato).")
    if not linhas:
        raise ExtratoInvalido("Nenhum lançamento encontrado no arquivo.")
    if len(linhas) > MAX_LINHAS:
        raise ExtratoInvalido(f"O arquivo tem mais de {MAX_LINHAS} lançamentos. Exporte um período menor.")
    return sorted(linhas, key=lambda x: (x["data"], x["descricao"]))
