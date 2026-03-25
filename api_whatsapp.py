"""
API Flask - ImobEx para Chatbot WhatsApp
Backend: Render (backend-cadastro-imoveis.onrender.com)
Banco:    SQLite - imobex_principal.db

Endpoints:
  GET  /api/imoveis                  → lista com filtros
  GET  /api/imoveis/<id>             → detalhes de um imóvel
  POST /api/agendamentos             → criar agendamento de visita
  GET  /api/agendamentos             → listar agendamentos
  GET  /health                       → verificação de saúde da API
"""

import os
import sqlite3
from datetime import datetime
from flask import Flask, request, jsonify
from flask_cors import CORS

# ============================================================
# CONFIGURAÇÃO
# ============================================================

app = Flask(__name__)
CORS(app)  # Permite chamadas do chatbot / WhatsApp

# Caminho do banco — ajuste se necessário no Render via variável de ambiente
DB_PATH = os.environ.get("DB_PATH", os.path.join(os.path.dirname(__file__), "dist", "imobex_principal.db"))
BASE_IMG_URL = os.environ.get("BASE_IMG_URL", "https://backend-cadastro-imoveis.onrender.com/db_imagens")


# ============================================================
# UTILITÁRIOS
# ============================================================

def get_db():
    """Abre conexão com o SQLite e retorna linhas como dicionários."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def formatar_moeda(valor):
    """Formata valor numérico para BRL (ex: R$ 1.250.000,00)."""
    if valor is None:
        return None
    try:
        return f"R$ {float(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (ValueError, TypeError):
        return None


def garantir_tabela_agendamentos(conn):
    """Cria a tabela de agendamentos se ainda não existir."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS agendamentos_visita (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            imovel_id     INTEGER NOT NULL,
            nome_cliente  TEXT    NOT NULL,
            telefone      TEXT    NOT NULL,
            email         TEXT,
            data_visita   TEXT    NOT NULL,
            horario       TEXT    NOT NULL,
            mensagem      TEXT,
            status        TEXT    DEFAULT 'Pendente',
            origem        TEXT    DEFAULT 'WhatsApp',
            data_criacao  TEXT    DEFAULT (datetime('now','localtime')),
            FOREIGN KEY (imovel_id) REFERENCES imoveis(id)
        )
    """)
    conn.commit()


# ============================================================
# HEALTH CHECK
# ============================================================

@app.route("/health", methods=["GET"])
def health():
    """Verifica se a API está respondendo e se o banco está acessível."""
    try:
        conn = get_db()
        total = conn.execute("SELECT COUNT(*) FROM imoveis WHERE status = 'Disponível'").fetchone()[0]
        conn.close()
        return jsonify({
            "status": "ok",
            "imoveis_disponiveis": total,
            "timestamp": datetime.now().isoformat()
        })
    except Exception as e:
        return jsonify({"status": "erro", "detalhe": str(e)}), 500


# ============================================================
# IMÓVEIS
# ============================================================

@app.route("/api/imoveis", methods=["GET"])
def listar_imoveis():
    """
    Lista imóveis disponíveis com filtros opcionais.

    Query params:
      tipo        → Apartamento, Casa, Terreno ...
      finalidade  → Venda, Locação, Venda e Locação
      bairro      → nome do bairro (busca parcial)
      cidade      → nome da cidade (busca parcial)
      uf          → sigla do estado (ex: SP)
      quartos     → mínimo de quartos
      vagas       → mínimo de vagas
      valor_min   → valor mínimo (venda ou locação)
      valor_max   → valor máximo (venda ou locação)
      pagina      → número da página (padrão: 1)
      por_pagina  → itens por página (padrão: 10, máx: 50)
    """
    try:
        conn = get_db()

        # --- Parâmetros de filtro ---
        tipo       = request.args.get("tipo")
        finalidade = request.args.get("finalidade")
        bairro     = request.args.get("bairro")
        cidade     = request.args.get("cidade")
        uf         = request.args.get("uf")
        quartos    = request.args.get("quartos", type=int)
        vagas      = request.args.get("vagas", type=int)
        valor_min  = request.args.get("valor_min", type=float)
        valor_max  = request.args.get("valor_max", type=float)
        pagina     = max(1, request.args.get("pagina", 1, type=int))
        por_pagina = min(50, max(1, request.args.get("por_pagina", 10, type=int)))

        # --- Montagem dinâmica da query ---
        query  = "SELECT i.* FROM imoveis i WHERE i.status = 'Disponível'"
        params = []

        if tipo:
            query += " AND i.tipo = ?"
            params.append(tipo)
        if finalidade:
            query += " AND i.finalidade = ?"
            params.append(finalidade)
        if bairro:
            query += " AND i.bairro LIKE ?"
            params.append(f"%{bairro}%")
        if cidade:
            query += " AND i.cidade LIKE ?"
            params.append(f"%{cidade}%")
        if uf:
            query += " AND i.uf = ?"
            params.append(uf.upper())
        if quartos:
            query += " AND i.quartos >= ?"
            params.append(quartos)
        if vagas:
            query += " AND i.vagas >= ?"
            params.append(vagas)
        if valor_min:
            query += " AND (i.valor_venda >= ? OR i.valor_locacao >= ?)"
            params.extend([valor_min, valor_min])
        if valor_max:
            query += " AND (i.valor_venda <= ? OR i.valor_locacao <= ?)"
            params.extend([valor_max, valor_max])

        # Total de resultados
        total = conn.execute(
            f"SELECT COUNT(*) FROM ({query})", params
        ).fetchone()[0]

        # Paginação
        offset = (pagina - 1) * por_pagina
        query += " ORDER BY i.id DESC LIMIT ? OFFSET ?"
        params.extend([por_pagina, offset])

        rows = conn.execute(query, params).fetchall()

        imoveis = []
        for row in rows:
            item = dict(row)

            # Busca imagens do imóvel
            imagens_db = conn.execute(
                "SELECT arquivo FROM imagens_imoveis WHERE imovel_id = ? ORDER BY id",
                (item["id"],)
            ).fetchall()

            item["imagens"] = [
                f"{BASE_IMG_URL}/{img['arquivo']}" for img in imagens_db
            ]
            item["imagem_principal"] = item["imagens"][0] if item["imagens"] else None
            item["valor_venda_fmt"]   = formatar_moeda(item.get("valor_venda"))
            item["valor_locacao_fmt"] = formatar_moeda(item.get("valor_locacao"))
            item["url_pagina"]        = f"https://antoniofurtadosp.github.io/imoveis-site/imovel_{item['id']}.html"

            imoveis.append(item)

        conn.close()

        return jsonify({
            "sucesso": True,
            "total": total,
            "pagina": pagina,
            "por_pagina": por_pagina,
            "total_paginas": (total + por_pagina - 1) // por_pagina,
            "imoveis": imoveis
        })

    except Exception as e:
        return jsonify({"sucesso": False, "erro": str(e)}), 500


@app.route("/api/imoveis/<int:imovel_id>", methods=["GET"])
def detalhe_imovel(imovel_id):
    """Retorna todos os dados de um imóvel específico pelo ID."""
    try:
        conn = get_db()

        row = conn.execute(
            """
            SELECT i.*, p.nome_completo AS proprietario_nome
            FROM imoveis i
            LEFT JOIN proprietarios p ON i.proprietario_id = p.id
            WHERE i.id = ?
            """,
            (imovel_id,)
        ).fetchone()

        if not row:
            conn.close()
            return jsonify({"sucesso": False, "erro": "Imóvel não encontrado"}), 404

        imovel = dict(row)

        imagens_db = conn.execute(
            "SELECT arquivo FROM imagens_imoveis WHERE imovel_id = ? ORDER BY id",
            (imovel_id,)
        ).fetchall()

        imovel["imagens"]          = [f"{BASE_IMG_URL}/{img['arquivo']}" for img in imagens_db]
        imovel["imagem_principal"] = imovel["imagens"][0] if imovel["imagens"] else None
        imovel["valor_venda_fmt"]  = formatar_moeda(imovel.get("valor_venda"))
        imovel["valor_locacao_fmt"]= formatar_moeda(imovel.get("valor_locacao"))
        imovel["url_pagina"]       = f"https://antoniofurtadosp.github.io/imoveis-site/imovel_{imovel_id}.html"

        # Remove dados sensíveis (proprietário não deve ir ao chatbot)
        imovel.pop("proprietario_id", None)
        imovel.pop("proprietario_nome", None)

        conn.close()
        return jsonify({"sucesso": True, "imovel": imovel})

    except Exception as e:
        return jsonify({"sucesso": False, "erro": str(e)}), 500


# ============================================================
# AGENDAMENTOS DE VISITA
# ============================================================

@app.route("/api/agendamentos", methods=["POST"])
def criar_agendamento():
    """
    Cria um agendamento de visita via chatbot do WhatsApp.

    Body JSON esperado:
      {
        "imovel_id":    1,
        "nome_cliente": "João Silva",
        "telefone":     "11999999999",
        "email":        "joao@email.com",   (opcional)
        "data_visita":  "2025-08-20",
        "horario":      "14:00",
        "mensagem":     "Tenho interesse em visitar" (opcional)
      }
    """
    try:
        dados = request.get_json()
        if not dados:
            return jsonify({"sucesso": False, "erro": "Body JSON não encontrado"}), 400

        # Validação dos campos obrigatórios
        obrigatorios = ["imovel_id", "nome_cliente", "telefone", "data_visita", "horario"]
        faltando = [c for c in obrigatorios if not dados.get(c)]
        if faltando:
            return jsonify({
                "sucesso": False,
                "erro": f"Campos obrigatórios ausentes: {', '.join(faltando)}"
            }), 400

        conn = get_db()
        garantir_tabela_agendamentos(conn)

        # Verifica se o imóvel existe e está disponível
        imovel = conn.execute(
            "SELECT id, endereco, bairro, cidade, tipo FROM imoveis WHERE id = ? AND status = 'Disponível'",
            (dados["imovel_id"],)
        ).fetchone()

        if not imovel:
            conn.close()
            return jsonify({"sucesso": False, "erro": "Imóvel não encontrado ou não disponível"}), 404

        conn.execute(
            """
            INSERT INTO agendamentos_visita
                (imovel_id, nome_cliente, telefone, email, data_visita, horario, mensagem, origem)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'WhatsApp')
            """,
            (
                dados["imovel_id"],
                dados["nome_cliente"],
                dados["telefone"],
                dados.get("email"),
                dados["data_visita"],
                dados["horario"],
                dados.get("mensagem"),
            )
        )
        conn.commit()

        agendamento_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.close()

        return jsonify({
            "sucesso": True,
            "mensagem": "Agendamento criado com sucesso!",
            "agendamento_id": agendamento_id,
            "confirmacao": {
                "imovel": f"{dict(imovel)['tipo']} em {dict(imovel)['bairro']}, {dict(imovel)['cidade']}",
                "data": dados["data_visita"],
                "horario": dados["horario"],
                "contato_corretor": "+55 11 96904-3012"
            }
        }), 201

    except Exception as e:
        return jsonify({"sucesso": False, "erro": str(e)}), 500


@app.route("/api/agendamentos", methods=["GET"])
def listar_agendamentos():
    """
    Lista agendamentos (uso interno/corretor).
    Query params: status (Pendente/Confirmado/Cancelado), imovel_id
    """
    try:
        # Proteção simples via token de admin
        token = request.headers.get("X-Admin-Token")
        admin_token = os.environ.get("ADMIN_TOKEN", "imobex_admin_2025")
        if token != admin_token:
            return jsonify({"sucesso": False, "erro": "Não autorizado"}), 401

        conn = get_db()
        garantir_tabela_agendamentos(conn)

        status     = request.args.get("status")
        imovel_id  = request.args.get("imovel_id", type=int)

        query  = """
            SELECT a.*, i.tipo, i.bairro, i.cidade, i.endereco
            FROM agendamentos_visita a
            LEFT JOIN imoveis i ON a.imovel_id = i.id
            WHERE 1=1
        """
        params = []

        if status:
            query += " AND a.status = ?"
            params.append(status)
        if imovel_id:
            query += " AND a.imovel_id = ?"
            params.append(imovel_id)

        query += " ORDER BY a.data_visita ASC, a.horario ASC"

        rows = conn.execute(query, params).fetchall()
        conn.close()

        return jsonify({
            "sucesso": True,
            "total": len(rows),
            "agendamentos": [dict(r) for r in rows]
        })

    except Exception as e:
        return jsonify({"sucesso": False, "erro": str(e)}), 500


# ============================================================
# INICIALIZAÇÃO
# ============================================================

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_ENV") == "development"
    print(f"🏢 ImobEx API rodando na porta {port}")
    print(f"📂 Banco de dados: {DB_PATH}")
    app.run(host="0.0.0.0", port=port, debug=debug)
