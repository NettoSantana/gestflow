# Caminho: apps/gestflow/painel_orcamento_whatsapp.py
# Último recode: 2026-12-15 01:25:09 (America/Bahia)
# Motivo: Enviar a composição privada ao usuário vinculado.

from playwright.sync_api import sync_playwright


def br(x):
    return ("R$ {:,.2f}".format(x)).translate(str.maketrans(".,", ",."))


def linhas(d):
    yield "Valor total", d["valor_escolhido"], "#1975c9"
    yield "Custos", d["custo_total"], "#a46500"
    yield "Lucro bruto (antes dos impostos)", d["lucro_bruto_estimado"], "#497e10"
    yield "Custo de mão de obra", d["custo_mao_obra"], ""
    yield "Adicionais de mão de obra", d["custo_adicionais_mao_obra"], ""
    yield "Acréscimo sugerido • mão de obra", d["venda_mao_obra"] + d["venda_adicionais_mao_obra"] - d[
        "custo_mao_obra"
    ] - d["custo_adicionais_mao_obra"], "light"
    yield "Custo de material", d["custo_material"], ""
    yield "Acréscimo sugerido • material", d["venda_material"] - d["custo_material"], "light"
    yield "Outros custos", d["custo_adicional"], ""
    yield "Impostos", d["impostos_estimados"], "#cf3139"
    yield "Administrativo", d["administrativo_valor"], ""
    yield "Reserva técnica", d["reserva_valor"], ""


def imagem(d):
    html = """<meta charset=utf-8><style>
    body{margin:0;background:#f6f9fd;padding:18px;font:600 18px Arial,sans-serif;color:white}
    main{border-radius:20px;overflow:hidden;box-shadow:0 2px 9px #13334a30}
    section{padding:11px 20px;border-bottom:1px solid #ffffff4f}
    b{display:block;font-size:21px;margin-top:5px}footer{margin:16px 0 0;border:3px solid;
    border-radius:16px;padding:18px;background:#f4faeb}footer b{font-size:28px;margin:10px 0}
    small{font-size:14px}</style><main>"""
    for label, valor, cor in linhas(d):
        estilo = (
            "background:#ebf9e9;color:#08683b" if cor == "light" else "background:" + (cor or "#102135")
        )
        html += f'<section style="{estilo}">{label}<b>{br(valor)}</b></section>'
    lucro = d["lucro_liquido_estimado"]
    cor = "#09673b" if lucro >= 0 else "#a12620"
    html += f"""</main><footer style="color:{cor}">RESULTADO LÍQUIDO ESTIMADO
        <b>{br(lucro)}</b>Margem de {d['margem_liquida_estimada']:.2f}%<br>
        <small>Após custos, impostos, administrativo e reserva.<br>Uso interno • Simulação GestFlow</small></footer>"""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-dev-shm-usage"])
        try:
            page = browser.new_page(
                viewport={"width": 500, "height": 800}, device_scale_factor=2, java_script_enabled=False
            )
            page.set_content(html)
            return page.screenshot(full_page=True, type="png")
        finally:
            browser.close()


def enviar(a, tel, chave, d):
    try:
        ok, _, mid, _ = a._upload_pdf_whatsapp(imagem(d), "previa.png", mime="image/png")
        if ok and a._wa_vinculo_resposta_autorizada(tel, chave):
            ok, _, _ = a.enviar_payload_whatsapp(
                tel,
                {"id": mid, "caption": "GestFlow • Prévia interna. Não encaminhe ao cliente."},
                tipo="image",
                texto_log="[prévia interna]",
                vinculo_piloto=True,
            )
            if ok:
                return ""
    except Exception as exc:
        a.app.logger.warning("WA painel indisponível: %s", type(exc).__name__)
    return "\n".join(f"{k} · {br(v)}" for k, v, _ in linhas(d)) + "\n"
