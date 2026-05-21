import streamlit as st
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from matplotlib.gridspec import GridSpec
import requests
from datetime import datetime, date
import io

st.set_page_config(page_title="Troon Capital - Calculadoras", page_icon="📉", layout="wide")
st.markdown('<style>\n    .stApp { background-color: #f5f7fa; }\n    .main .block-container { background-color: #f5f7fa; padding-top: 1rem; }\n    section[data-testid="stSidebar"] { background-color: #ffffff; border-right: 1px solid #e0e4ea; }\n    h1, h2, h3, h4 { color: #1a1f36; }\n    .stTabs [data-baseweb="tab-list"] { background-color: #ffffff; border-radius: 8px; padding: 4px; border: 1px solid #e0e4ea; }\n    .stTabs [data-baseweb="tab"] { color: #4a5568; font-weight: 600; border-radius: 6px; }\n    .stTabs [aria-selected="true"] { background-color: #0066cc; color: #ffffff !important; }\n    [data-testid="stMetric"] { background-color: #ffffff; border: 1px solid #e0e4ea; border-radius: 10px; padding: 16px; box-shadow: 0 1px 3px rgba(0,0,0,0.06); }\n    [data-testid="stMetricLabel"] { color: #6b7280; font-size: 0.8rem; }\n    [data-testid="stMetricValue"] { color: #1a1f36; font-weight: 700; }\n    .stButton > button { border-radius: 8px; font-weight: 600; }\n    hr { border-color: #e0e4ea; }\n</style>', unsafe_allow_html=True)

FERIADOS_BR = [
    date(2024,1,1),date(2024,2,12),date(2024,2,13),date(2024,3,29),
    date(2024,4,21),date(2024,5,1),date(2024,5,30),date(2024,9,7),
    date(2024,10,12),date(2024,11,2),date(2024,11,15),date(2024,11,20),date(2024,12,25),
    date(2025,1,1),date(2025,3,3),date(2025,3,4),date(2025,4,18),
    date(2025,4,21),date(2025,5,1),date(2025,6,19),date(2025,9,7),
    date(2025,10,12),date(2025,11,2),date(2025,11,15),date(2025,11,20),date(2025,12,25),
    date(2026,1,1),date(2026,2,16),date(2026,2,17),date(2026,4,3),
    date(2026,4,21),date(2026,5,1),date(2026,6,4),date(2026,9,7),
    date(2026,10,12),date(2026,11,2),date(2026,11,15),date(2026,11,20),date(2026,12,25),
]
FERIADOS_NP = [np.datetime64(f) for f in FERIADOS_BR]

def contar_dus(d1, d2, com_feriados=True):
    if com_feriados:
        return int(np.busday_count(d1, d2, holidays=FERIADOS_NP))
    return int(np.busday_count(d1, d2))

@st.cache_data(ttl=300)
def buscar_cdi_bacen():
    url_aa  = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.4389/dados/ultimos/1"
    url_dia = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.12/dados/ultimos/1"
    r1 = requests.get(url_aa,  headers={"Accept":"application/json"}, timeout=15)
    r2 = requests.get(url_dia, headers={"Accept":"application/json"}, timeout=15)
    r1.raise_for_status(); r2.raise_for_status()
    d1 = r1.json()[0]; d2 = r2.json()[0]
    cdi_aa  = float(d1["valor"].replace(",","."))
    cdi_dia = float(d2["valor"].replace(",","."))
    cdi_dt  = datetime.strptime(d1["data"], "%d/%m/%Y").date()
    return cdi_aa, cdi_dia, cdi_dt

@st.cache_data(ttl=3600)
def buscar_taxas_tesouro():
    import io as _io
    url = (
        "https://www.tesourotransparente.gov.br/ckan/dataset/"
        "df56aa42-484a-4a59-8184-7676580c81e3/resource/"
        "796d2059-14e9-44e3-80c9-2d9e30b405c1/download/"
        "precotaxatesourodireto.csv"
    )
    try:
        resp = requests.get(url, timeout=20, headers={"User-Agent":"Mozilla/5.0"})
        resp.raise_for_status()
        df = pd.read_csv(_io.StringIO(resp.content.decode("latin1")), sep=";", decimal=",")
        df.columns = [c.strip() for c in df.columns]
        df["Data Vencimento"] = pd.to_datetime(df["Data Vencimento"], dayfirst=True, errors="coerce")
        df["Data Base"]       = pd.to_datetime(df["Data Base"],       dayfirst=True, errors="coerce")
        data_max = df["Data Base"].max()
        df_hoje  = df[df["Data Base"] == data_max].copy()
        ltn  = {}
        ntnb = {}
        for _, row in df_hoje.iterrows():
            titulo = str(row.get("Tipo Titulo","")).strip()
            venc   = row["Data Vencimento"]
            if pd.isna(venc):
                continue
            venc_d = venc.date()
            try:
                taxa = float(str(row["Taxa Venda Manha"]).replace(",","."))
            except:
                continue
            if taxa <= 0:
                continue
            if titulo == "Tesouro Prefixado":
                ltn[venc_d] = taxa
            elif titulo == "Tesouro IPCA+":
                ntnb[venc_d] = taxa
        fonte = "Tesouro Transparente (ref. " + data_max.strftime("%d/%m/%Y") + ")"
        return ltn, ntnb, fonte
    except Exception as e:
        return {}, {}, "Indisponivel: " + str(e)


def inflacao_implicita_para_vencimento(data_venc, ltn, ntnb):
    """
    Inflacao implicita = LTN interpolada - NTN-B interpolada no mesmo vencimento.
    Extrapola linearmente alem do ultimo LTN disponivel.
    """
    if not ltn or not ntnb:
        return None, "Sem dados"
    hoje = date.today()
    def dias(d): return (d - hoje).days

    datas_ltn  = sorted(ltn.keys())
    datas_ntnb = sorted(ntnb.keys())
    taxas_ltn  = [ltn[d]  for d in datas_ltn]
    taxas_ntnb = [ntnb[d] for d in datas_ntnb]
    dias_ltn   = [dias(d) for d in datas_ltn]
    dias_ntnb  = [dias(d) for d in datas_ntnb]
    dias_alvo  = dias(data_venc)

    if dias_alvo <= 0:
        return None, "Vencimento no passado"

    taxa_ltn_i  = float(np.interp(dias_alvo, dias_ltn,  taxas_ltn))
    taxa_ntnb_i = float(np.interp(dias_alvo, dias_ntnb, taxas_ntnb))

    fonte = "Tesouro Transparente (interpolado)"
    if dias_alvo > max(dias_ltn):
        if len(dias_ltn) >= 2:
            slope = (taxas_ltn[-1] - taxas_ltn[-2]) / max(1, dias_ltn[-1] - dias_ltn[-2])
            taxa_ltn_i = taxas_ltn[-1] + slope * (dias_alvo - dias_ltn[-1])
        fonte = "Tesouro Transparente (extrapolado alem do ultimo LTN)"

    return round(taxa_ltn_i - taxa_ntnb_i, 4), fonte

def taxa_para_pct_cdi(taxa_nominal, cdi_aa):
    if cdi_aa <= 0: return None
    return (taxa_nominal / (cdi_aa/100)) * 100

def bloco_taxa(prefixo, cdi_aa, infl=4.5, pre=12.0, spread=6.0, pct=110.0, cdiplus=2.0):
    tipo = st.selectbox("Indexador",
        ["Pre Fixado","IPCA+","Pos Fixado (% CDI)","Pos Fixado (CDI+)"],
        key=f"tipo_{prefixo}")
    if tipo == "Pre Fixado":
        v    = st.number_input("Taxa (% a.a.)", min_value=0.0, value=pre, step=0.01, format="%.4f", key=f"pre_{prefixo}")
        taxa = v / 100
        desc = f"Pre {v:.4f}% a.a."
    elif tipo == "IPCA+":
        ci1,ci2 = st.columns(2)
        with ci1:
            ip = st.number_input("IPCA (% a.a.)", min_value=0.0, value=infl, step=0.01, format="%.4f", key=f"ipca_{prefixo}")
        with ci2:
            sp = st.number_input("Spread Real (% a.a.)", min_value=0.0, value=spread, step=0.01, format="%.4f", key=f"spr_{prefixo}")
        taxa = ((1+ip/100)*(1+sp/100))-1
        desc = f"IPCA {ip:.2f}%+{sp:.2f}% = {taxa*100:.4f}% a.a."
        st.info(f"Taxa nominal: {taxa*100:.4f}% a.a.")
    elif tipo == "Pos Fixado (% CDI)":
        v    = st.number_input("% do CDI", min_value=0.0, value=pct, step=0.1, format="%.2f", key=f"pct_{prefixo}")
        taxa = (cdi_aa/100)*(v/100)
        desc = f"{v:.2f}% CDI = {taxa*100:.4f}% a.a."
        st.info(f"Taxa nominal: {taxa*100:.4f}% a.a.  (CDI {cdi_aa:.2f}%)")
    else:
        v    = st.number_input("Spread CDI+ (% a.a.)", min_value=0.0, value=cdiplus, step=0.01, format="%.4f", key=f"cdiplus_{prefixo}")
        taxa = (cdi_aa/100)+(v/100)
        desc = f"CDI+{v:.4f}% = {taxa*100:.4f}% a.a."
        st.info(f"Taxa nominal: {taxa*100:.4f}% a.a.  (CDI {cdi_aa:.2f}%)")
    pct_cdi = taxa_para_pct_cdi(taxa, cdi_aa)
    return tipo, taxa, desc, pct_cdi

def calcular_pct_cdi_periodo(pu_entrada, pu_saida, cdi_dia_pct, du_periodo):
    if du_periodo <= 0 or pu_entrada <= 0: return None, None, None
    cdi_du       = cdi_dia_pct / 100
    rentab_papel = (pu_saida / pu_entrada) - 1
    rentab_cdi   = (1 + cdi_du) ** du_periodo - 1
    if rentab_cdi == 0: return rentab_papel*100, 0.0, None
    return rentab_papel*100, rentab_cdi*100, (rentab_papel/rentab_cdi)*100

def simular_breakeven_troca(pu_saida_mercado, pu_curva_hoje,
                             taxa_atual_aa, taxa_nova_aa,
                             cdi_aa, max_anos=30):
    taxa_atual_m = (1 + taxa_atual_aa) ** (1/12) - 1
    taxa_nova_m  = (1 + taxa_nova_aa)  ** (1/12) - 1
    cdi_m        = (1 + cdi_aa/100)    ** (1/12) - 1
    meses_max    = int(max_anos * 12)
    rows      = []
    val_a     = pu_saida_mercado
    val_b     = pu_saida_mercado
    val_ref   = pu_curva_hoje
    breakeven = None
    for m in range(meses_max + 1):
        cdi_acum = (1 + cdi_m) ** m - 1 if m > 0 else 0
        pct_a    = ((val_a / pu_saida_mercado) - 1) / cdi_acum * 100 if cdi_acum > 0 else 0
        pct_b    = ((val_b / pu_saida_mercado) - 1) / cdi_acum * 100 if cdi_acum > 0 else 0
        rows.append({
            "Mes"            : m,
            "Ano"            : round(m/12, 2),
            "A - Taxa Atual" : round(val_a, 4),
            "B - Taxa Nova"  : round(val_b, 4),
            "Ref - PU Curva" : round(val_ref, 4),
            "Dif. B-Ref"     : round(val_b - val_ref, 4),
            "A - % CDI acum" : round(pct_a, 2),
            "B - % CDI acum" : round(pct_b, 2),
        })
        if breakeven is None and val_b >= val_ref and m > 0:
            breakeven = m
        val_a   *= (1 + taxa_atual_m)
        val_b   *= (1 + taxa_nova_m)
        val_ref *= (1 + taxa_atual_m)
    return pd.DataFrame(rows), breakeven

def gerar_grafico_breakeven_troca(df, breakeven, pu_saida, pu_curva,
                                   taxa_atual_aa, taxa_nova_aa,
                                   pct_cdi_atual, pct_cdi_nova,
                                   desc_atual, desc_nova, cdi_aa):
    fig = plt.figure(figsize=(15, 8))
    fig.patch.set_facecolor("#f5f7fa")
    gs  = GridSpec(1, 2, figure=fig, wspace=0.35)
    C,T,TX,G,BG,AM,VD = "#0066cc","#e53e3e","#1a1f36","#e0e4ea","#ffffff","#d97706","#16a34a"

    meses  = df["Mes"].values
    val_a  = df["A - Taxa Atual"].values
    val_b  = df["B - Taxa Nova"].values
    val_ref= df["Ref - PU Curva"].values
    max_m  = int(meses[-1])
    ticks_m   = [int(a*12) for a in range(0, int(max_m/12)+2) if int(a*12) <= max_m]
    ticks_lbl = [f"{a}a" if a > 0 else "0" for a in range(len(ticks_m))]

    ax1 = fig.add_subplot(gs[0, 0])
    ax1.set_facecolor(BG)
    ax1.plot(meses, val_ref, color=C,  lw=2.0, ls="--", label=f"Ref — PU Curva ({taxa_atual_aa*100:.2f}% a.a.)")
    ax1.plot(meses, val_a,   color=T,  lw=1.8, ls=":",  label="A — Reaplicou taxa atual")
    ax1.plot(meses, val_b,   color=VD, lw=2.5,           label=f"B — Nova taxa ({desc_nova})")
    ax1.fill_between(meses, val_b, val_ref, where=val_b < val_ref,  alpha=0.15, color=T,  label="Deficit (B < Ref)")
    ax1.fill_between(meses, val_b, val_ref, where=val_b >= val_ref, alpha=0.15, color=VD, label="Recuperacao (B >= Ref)")
    ax1.scatter([0], [pu_saida], color=T, s=100, zorder=6)
    ax1.scatter([0], [pu_curva], color=C, s=100, zorder=6)
    ax1.annotate(f"PU Mercado R${pu_saida:,.4f}",
                 xy=(0, pu_saida), color=T, fontsize=8,
                 xytext=(max_m*0.01, pu_saida*(0.996 if pu_saida < pu_curva else 1.002)))
    ax1.annotate(f"PU Curva R${pu_curva:,.4f}",
                 xy=(0, pu_curva), color=C, fontsize=8,
                 xytext=(max_m*0.01, pu_curva*(1.002 if pu_curva > pu_saida else 0.996)))
    if breakeven:
        vb = df.loc[df["Mes"]==breakeven, "B - Taxa Nova"].values[0]
        ax1.axvline(breakeven, color=AM, lw=2.5, ls=":")
        ax1.annotate(f"  BREAKEVEN\n  Mes {breakeven}\n  (~{breakeven//12}a {breakeven%12}m)",
                     xy=(breakeven, vb), color=AM, fontsize=10, fontweight="bold",
                     xytext=(breakeven + max_m*0.02, vb*0.997))
    else:
        ax1.text(0.5, 0.5, "Sem breakeven no horizonte",
                 transform=ax1.transAxes, ha="center", va="center",
                 color=T, fontsize=12, fontweight="bold", alpha=0.4)
    ax1.set_xticks(ticks_m); ax1.set_xticklabels(ticks_lbl)
    ax1.set_title("Breakeven da Troca — Nova Taxa vs PU Curva", color=TX, fontsize=13)
    ax1.set_xlabel("Horizonte apos a saida", color=TX)
    ax1.set_ylabel("Valor (R$)", color=TX)
    ax1.tick_params(colors=TX)
    ax1.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x,_: f"R${x:,.4f}"))
    ax1.grid(color=G, ls="--", lw=0.5); ax1.spines[:].set_color(G)
    ax1.legend(facecolor="#ffffff", edgecolor=G, labelcolor=TX, fontsize=9)

    ax3 = fig.add_subplot(gs[0, 1])
    ax3.set_facecolor(BG); ax3.axis("off")
    desagio     = pu_saida - pu_curva
    desagio_pct = (pu_saida/pu_curva - 1)*100 if pu_curva > 0 else 0
    cor_des     = VD if desagio >= 0 else T
    val_b_final = val_b[-1]
    val_ref_fin = val_ref[-1]
    ganho_final = val_b_final - val_ref_fin
    cor_ganho   = VD if ganho_final >= 0 else T
    p_cdi_a = f"{pct_cdi_atual:.2f}% CDI" if pct_cdi_atual else "N/D"
    p_cdi_b = f"{pct_cdi_nova:.2f}% CDI"  if pct_cdi_nova  else "N/D"
    linhas = [
        ("RESUMO",             "",                                                "#1a1f36", 12, True ),
        ("----------",         "",                                                 G,         7, False),
        ("PU Curva",           f"R$ {pu_curva:,.4f}",                            C,         9, False),
        ("PU Mercado",         f"R$ {pu_saida:,.4f}",                            T,         9, False),
        ("Desagio / Agio",     f"R$ {desagio:,.4f} ({desagio_pct:+.2f}%)",     cor_des,  10, True ),
        ("----------",         "",                                                 G,         7, False),
        ("Taxa Atual",         f"{taxa_atual_aa*100:.4f}% a.a.",                  C,         9, False),
        ("% CDI Atual",        p_cdi_a,                                            C,         9, False),
        ("Taxa Nova",          f"{taxa_nova_aa*100:.4f}% a.a.",                   VD,        9, False),
        ("% CDI Nova",         p_cdi_b,                                            VD,        9, False),
        ("----------",         "",                                                 G,         7, False),
        ("Val. Final Ref.",    f"R$ {val_ref_fin:,.4f}",                          C,         9, False),
        ("Val. Final Nova",    f"R$ {val_b_final:,.4f}",                          VD,        9, False),
        ("Ganho B vs Ref.",    f"R$ {ganho_final:,.4f}",                          cor_ganho, 10, True),
        ("----------",         "",                                                 G,         7, False),
    ]
    if breakeven:
        linhas += [
            ("BREAKEVEN",  f"Mes {breakeven}",                               AM, 12, True ),
            ("equivale a", f"{breakeven//12} anos e {breakeven%12} meses", AM, 10, False),
        ]
    else:
        melhor = "B Nova" if val_b_final >= val_ref_fin else "Referencia"
        linhas += [("Sem breakeven", f"{melhor} sempre melhor", cor_ganho, 10, True)]
    y = 0.97
    for lb, vl, cor, sz, bold in linhas:
        peso = "bold" if bold else "normal"
        if vl:
            ax3.text(0.03, y, lb+":", transform=ax3.transAxes, color=TX, fontsize=sz, fontweight=peso, va="top")
            ax3.text(0.97, y, vl, transform=ax3.transAxes, color=cor, fontsize=sz, fontweight=peso, va="top", ha="right")
        else:
            ax3.text(0.5, y, lb, transform=ax3.transAxes, color=cor, fontsize=sz, fontweight=peso, va="top", ha="center")
        y -= 0.072
    plt.suptitle("Breakeven da Troca de Papel", color=TX, fontsize=14, fontweight="bold", y=1.01)
    return fig

def simular_breakeven_cdi(pu_compra, pu_venda, cmd, cdi_diario_pct, max_anos=30):
    cdi_du  = cdi_diario_pct / 100
    max_dus = int(max_anos * 252)
    rows, bk_compra, bk_cmd, capital = [], None, None, pu_venda
    for du in range(max_dus + 1):
        fc = capital - pu_compra
        fm = capital - cmd
        rows.append({"DU":du,"Mes (aprox.)":round(du/21,1),"Ano (aprox.)":round(du/252,2),
                      "Capital (CDI)":capital,"PU Compra":pu_compra,"CMD (Curva)":cmd,
                      "Dif. PU Compra":fc,"Dif. CMD":fm})
        if bk_compra is None and fc >= 0 and du > 0: bk_compra = du
        if bk_cmd    is None and fm >= 0 and du > 0: bk_cmd    = du
        capital *= (1 + cdi_du)
    return pd.DataFrame(rows), bk_compra, bk_cmd

def gerar_grafico_bk_cdi(df, bk_compra, bk_cmd, pu_compra, pu_venda, cmd, cdi_aa):
    fig = plt.figure(figsize=(14, 9))
    fig.patch.set_facecolor("#f5f7fa")
    gs = GridSpec(2, 2, figure=fig, hspace=0.45, wspace=0.35)
    C,T,TX,G,BG,AM,PU = "#0066cc","#e53e3e","#1a1f36","#e0e4ea","#ffffff","#d97706","#7c3aed"
    max_du    = df["DU"].max()
    ticks_du  = [int(a*252) for a in range(0, int(max_du/252)+2) if int(a*252) <= max_du]
    ticks_lbl = [f"{a}a" if a > 0 else "0" for a in range(len(ticks_du))]
    ax1 = fig.add_subplot(gs[0, :])
    ax1.set_facecolor(BG)
    ax1.plot(df["DU"], df["Capital (CDI)"], color=C, lw=2.5, label=f"Capital no CDI ({cdi_aa:.2f}% a.a.)")
    ax1.axhline(pu_compra, color=T,  lw=2, ls="--", label=f"PU Compra: R$ {pu_compra:,.4f}")
    ax1.axhline(cmd,       color=PU, lw=2, ls="-.", label=f"CMD (Curva): R$ {cmd:,.4f}")
    ax1.fill_between(df["DU"], df["Capital (CDI)"], pu_compra, where=df["Capital (CDI)"] < pu_compra, alpha=0.12, color=T)
    ax1.fill_between(df["DU"], df["Capital (CDI)"], pu_compra, where=df["Capital (CDI)"] >= pu_compra, alpha=0.10, color=C)
    if bk_compra:
        v = df.loc[df["DU"]==bk_compra,"Capital (CDI)"].values[0]
        ax1.axvline(bk_compra, color=T, lw=1.5, ls=":")
        ax1.annotate(f"  BK PU Compra\n  {bk_compra} d.u.\n  ({bk_compra/252:.1f}a)",
                     xy=(bk_compra,v), color=T, fontsize=9, fontweight="bold",
                     xytext=(bk_compra+max_du*0.02, v*1.005))
    if bk_cmd:
        v2 = df.loc[df["DU"]==bk_cmd,"Capital (CDI)"].values[0]
        ax1.axvline(bk_cmd, color=PU, lw=1.5, ls=":")
        ax1.annotate(f"  BK CMD\n  {bk_cmd} d.u.\n  ({bk_cmd/252:.1f}a)",
                     xy=(bk_cmd,v2), color=PU, fontsize=9, fontweight="bold",
                     xytext=(bk_cmd+max_du*0.02, v2*0.995))
    ax1.text(max_du*0.01, pu_venda*1.001, f"PU Mercado: R$ {pu_venda:,.4f}", color=AM, fontsize=9, fontstyle="italic")
    ax1.set_xticks(ticks_du); ax1.set_xticklabels(ticks_lbl)
    ax1.set_title("Evolucao do Capital - Breakeven PU Compra e CMD", color=TX, fontsize=13)
    ax1.set_xlabel("Tempo apos a venda", color=TX); ax1.set_ylabel("Valor (R$)", color=TX)
    ax1.tick_params(colors=TX)
    ax1.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x,_: f"R${x:,.4f}"))
    ax1.grid(color=G, ls="--", lw=0.5); ax1.spines[:].set_color(G)
    ax1.legend(facecolor="#ffffff", edgecolor=G, labelcolor=TX, fontsize=9)
    ax3 = fig.add_subplot(gs[1, 1]); ax3.set_facecolor(BG); ax3.axis("off")
    plt.suptitle("Calculadora de Breakeven - PU Compra e CMD vs CDI",
                 color=TX, fontsize=14, fontweight="bold", y=0.995)
    return fig

# ============================================================
# INTERFACE
# ============================================================
st.markdown("<div style='background:#ffffff;padding:20px 28px;border-radius:10px;\n            border-left:4px solid #0066cc;margin-bottom:24px;\n            box-shadow:0 1px 4px rgba(0,0,0,0.08)'>\n    <h2 style='margin:0;color:#0066cc'>Troon Capital</h2>\n    <p style='margin:4px 0 0 0;color:#6b7280'>Calculadoras de Renda Fixa</p>\n</div>", unsafe_allow_html=True)
aba1, aba2, aba3 = st.tabs(["Troca de Papel", "Breakeven CDI", "Dias Uteis"])

with aba1:
    st.markdown("### Analise de Troca de Papel")
    st.caption("Bloco 1: retorno historico | Bloco 2: breakeven da troca prospectiva")
    st.markdown("---")

    col_cdi1, col_cdi2 = st.columns([4, 1])
    with col_cdi1:
        try:
            cdi_aa_b, cdi_dia_b, cdi_dt_b = buscar_cdi_bacen()
            st.success(f"CDI Bacen: {cdi_aa_b:.4f}% a.a. | {cdi_dia_b:.6f}% ao dia | ref. {cdi_dt_b.strftime('%d/%m/%Y')} | SGS 4389")
            cdi_disponivel = True
        except Exception as e:
            st.warning(f"CDI indisponivel ({e}). Usando 13.75%.")
            cdi_aa_b = 13.75; cdi_dia_b = ((1+13.75/100)**(1/252)-1)*100; cdi_disponivel = False
    with col_cdi2:
        if st.button("Atualizar CDI", use_container_width=True, key="ref1"):
            st.cache_data.clear(); st.rerun()
    cdi_ref = cdi_aa_b

    # Busca Tesouro Transparente silenciosamente
    with st.spinner("Buscando taxas do Tesouro Transparente..."):
        ltn_dict, ntnb_dict, fonte_tesouro = buscar_taxas_tesouro()
    if ltn_dict:
        st.success(f"Tesouro Transparente: {len(ltn_dict)} vencimentos LTN | {len(ntnb_dict)} vencimentos NTN-B | {fonte_tesouro}")
    else:
        st.warning(f"Tesouro Transparente indisponivel ({fonte_tesouro}). Inflacao sera manual se necessario.")

    st.markdown("---")

    # ── BLOCO 1 ───────────────────────────────────────────────
    st.markdown("### Bloco 1 — Retorno Historico no Periodo")
    b1c1,b1c2,b1c3 = st.columns(3)
    with b1c1:
        pu_aplicacao     = st.number_input("PU de Aplicacao (entrada)", min_value=0.0, value=800.0, step=0.000001, format="%.6f")
    with b1c2:
        pu_curva_hoje    = st.number_input("PU na Curva (valor justo hoje)", min_value=0.0, value=850.0, step=0.000001, format="%.6f")
    with b1c3:
        pu_saida_mercado = st.number_input("PU de Saida a Mercado", min_value=0.0, value=780.0, step=0.000001, format="%.6f")

    b1d1,b1d2 = st.columns(2)
    with b1d1:
        data_aplicacao = st.date_input("Data de Aplicacao", value=date(2023,1,1), format="DD/MM/YYYY", key="dap1")
    with b1d2:
        data_saida     = st.date_input("Data de Saida", value=date.today(), format="DD/MM/YYYY", key="ds1")

    if data_saida > data_aplicacao:
        du_hist = contar_dus(data_aplicacao, data_saida, com_feriados=True)
        st.info(f"Periodo no papel: {du_hist} d.u. (~{du_hist//21} meses / {du_hist/252:.2f} anos)")
        rentab_p, rentab_c, pct_cdi_hist = calcular_pct_cdi_periodo(
            pu_aplicacao, pu_saida_mercado, cdi_dia_b, du_hist)
        desagio_hist     = pu_saida_mercado - pu_curva_hoje
        desagio_hist_pct = (pu_saida_mercado/pu_curva_hoje - 1)*100 if pu_curva_hoje > 0 else 0
        h1,h2,h3,h4 = st.columns(4)
        h1.metric("PU Aplicacao",       f"R$ {pu_aplicacao:,.6f}")
        h2.metric("PU Saida Mercado",   f"R$ {pu_saida_mercado:,.6f}")
        h3.metric("Rentab. do Papel",   f"{rentab_p:+.4f}%" if rentab_p is not None else "N/D", f"{du_hist} d.u.")
        h4.metric("Rentab. CDI Periodo",f"{rentab_c:.4f}%"  if rentab_c is not None else "N/D")
        st.markdown("")
        hh1,hh2,hh3 = st.columns(3)
        hh1.metric("% do CDI no Periodo",
                   f"{pct_cdi_hist:.2f}% do CDI" if pct_cdi_hist is not None else "N/D",
                   f"{du_hist} d.u. c/ feriados BR")
        hh2.metric("PU Curva (justo)",  f"R$ {pu_curva_hoje:,.6f}")
        hh3.metric("Desagio / Agio",    f"R$ {desagio_hist:,.4f}", f"{desagio_hist_pct:+.2f}%", delta_color="normal")

    st.markdown("---")

    # ── BLOCO 2 ───────────────────────────────────────────────
    st.markdown("### Bloco 2 — Breakeven da Troca")
    st.info(f"Ponto de partida: PU Saida a Mercado = **R$ {pu_saida_mercado:,.6f}** | PU Curva = **R$ {pu_curva_hoje:,.6f}** (do Bloco 1)")

    dv1, dv2 = st.columns(2)
    with dv1:
        st.date_input("Data de Saida", value=data_saida, format="DD/MM/YYYY", key="dsb2", disabled=True)
    with dv2:
        data_venc = st.date_input("Data de Vencimento", value=date(2030,1,1), format="DD/MM/YYYY", key="dvp",
                                  on_change=lambda: st.session_state.pop("ipca_atual1", None) or st.session_state.pop("ipca_nova1", None))

    max_anos_sim = st.slider("Horizonte maximo da simulacao (anos)", 1, 40, 15)

    # Busca inflacao implicita silenciosamente para pre-preencher campo IPCA+
    if ltn_dict and ntnb_dict:
        infl_auto, infl_fonte = inflacao_implicita_para_vencimento(data_venc, ltn_dict, ntnb_dict)
        infl_default = float(infl_auto) if infl_auto is not None else 4.5
    else:
        infl_auto    = None
        infl_fonte   = "indisponivel"
        infl_default = 4.5

    # Força atualização do campo IPCA quando vencimento muda
    if "ultimo_venc" not in st.session_state:
        st.session_state["ultimo_venc"] = data_venc
    if st.session_state["ultimo_venc"] != data_venc:
        st.session_state["ultimo_venc"] = data_venc
        for k in ["ipca_atual1", "ipca_nova1"]:
            if k in st.session_state:
                del st.session_state[k]

    # Mostra info da inflacao ANTES dos blocos de taxa
    if infl_auto is not None:
        st.info(
            f"Inflacao implicita calculada automaticamente: **{infl_auto:.4f}%** "
            f"| {infl_fonte} "
            f"| Pre-preenchida no campo IPCA abaixo (editavel)"
        )
    else:
        st.warning("Tesouro Transparente indisponivel. Preencha o campo IPCA manualmente se necessario.")

    b2c1, b2c2 = st.columns(2)
    with b2c1:
        st.markdown("**Taxa do Papel Atual:**")
        tipo_atual, taxa_atual_aa, desc_atual, pct_cdi_atual = bloco_taxa(
            "atual1", cdi_ref, infl=infl_default, pre=12.0, spread=6.0, pct=100.0, cdiplus=0.0)
    with b2c2:
        st.markdown("**Taxa da Nova Aplicacao:**")
        tipo_nova, taxa_nova_aa, desc_nova, pct_cdi_nova = bloco_taxa(
            "nova1", cdi_ref, infl=infl_default, pre=14.0, spread=6.5, pct=110.0, cdiplus=2.0)

    if st.button("Calcular Breakeven da Troca", use_container_width=True, type="primary", key="btn_troca"):
        erros = []
        if pu_saida_mercado <= 0: erros.append("PU de Saida deve ser maior que zero.")
        if pu_curva_hoje    <= 0: erros.append("PU Curva deve ser maior que zero.")
        if data_venc <= data_saida: erros.append("Vencimento deve ser posterior a data de saida.")
        for e in erros:
            st.error(e)
        if erros: st.stop()

        st.markdown("---")
        st.markdown("#### Comparativo em % do CDI")
        cv1,cv2,cv3,cv4 = st.columns(4)
        cv1.metric("Taxa Papel Atual",  f"{taxa_atual_aa*100:.4f}% a.a.", desc_atual)
        cv2.metric("% CDI Papel Atual", f"{pct_cdi_atual:.2f}% do CDI" if pct_cdi_atual else "N/D")
        cv3.metric("Taxa Nova",         f"{taxa_nova_aa*100:.4f}% a.a.", desc_nova)
        cv4.metric("% CDI Nova Taxa",   f"{pct_cdi_nova:.2f}% do CDI"  if pct_cdi_nova  else "N/D")

        df_bk, breakeven = simular_breakeven_troca(
            pu_saida_mercado, pu_curva_hoje,
            taxa_atual_aa, taxa_nova_aa,
            cdi_ref, max_anos_sim)

        st.markdown("")
        if breakeven:
            anos_bk  = breakeven // 12
            meses_bk = breakeven % 12
            st.success(f"BREAKEVEN: **{breakeven} meses** (~{anos_bk} anos e {meses_bk} meses)")
        else:
            melhor = "Nova Taxa" if df_bk["B - Taxa Nova"].iloc[-1] >= df_bk["Ref - PU Curva"].iloc[-1] else "Referencia"
            st.info(f"Sem breakeven em {max_anos_sim} anos. {melhor} sempre melhor.")

        fig = gerar_grafico_breakeven_troca(
            df_bk, breakeven,
            pu_saida_mercado, pu_curva_hoje,
            taxa_atual_aa, taxa_nova_aa,
            pct_cdi_atual, pct_cdi_nova,
            desc_atual, desc_nova, cdi_ref)
        st.pyplot(fig, use_container_width=True)

with aba2:
    st.markdown("### Breakeven CDI")
    st.caption("Calcula o tempo para recuperar o PU de Compra e o CMD aplicando no CDI")
    st.markdown("---")
    col_cdi1, col_cdi2 = st.columns([4, 1])
    with col_cdi1:
        try:
            cdi_aa_b2, cdi_dia_b2, cdi_dt_b2 = buscar_cdi_bacen()
            st.success(f"CDI Bacen: {cdi_aa_b2:.4f}% a.a. | {cdi_dia_b2:.6f}% ao dia | ref. {cdi_dt_b2.strftime('%d/%m/%Y')}")
            cdi_disp2 = True
        except:
            cdi_aa_b2, cdi_dia_b2, cdi_dt_b2 = None, None, None
            cdi_disp2 = False
            st.warning("CDI indisponivel. Use o campo manual.")
    with col_cdi2:
        if st.button("Atualizar CDI", use_container_width=True, key="ref2"):
            st.cache_data.clear(); st.rerun()
    st.markdown("#### Parametros")
    col1,col2,col3 = st.columns(3)
    with col1:
        pu_compra2 = st.number_input("PU de Compra (R$)", min_value=0.0, value=800.0, step=0.000001, format="%.6f", key="pc2")
    with col2:
        cmd2 = st.number_input("CMD / Valor na Curva (R$)", min_value=0.0, value=820.0, step=0.000001, format="%.6f", key="cmd2")
    with col3:
        pu_venda2 = st.number_input("PU Mercado / Venda (R$)", min_value=0.0, value=760.0, step=0.000001, format="%.6f", key="pv2")
    col4,col5 = st.columns(2)
    with col4:
        data_compra2 = st.date_input("Data de Compra", value=date(2024,1,1), format="DD/MM/YYYY", key="dc2")
    with col5:
        data_venda2 = st.date_input("Data de Venda", value=date.today(), format="DD/MM/YYYY", key="dv2")
    if data_venda2 > data_compra2:
        du_prev2 = contar_dus(data_compra2, data_venda2, com_feriados=True)
        st.info(f"{data_compra2.strftime('%d/%m/%Y')} -> {data_venda2.strftime('%d/%m/%Y')} | {du_prev2} d.u. (~{du_prev2//21} meses / {du_prev2/252:.2f} anos)")
    col6,col7 = st.columns(2)
    with col6:
        max_anos2 = st.slider("Horizonte (anos)", 1, 40, 10, key="ma2")
    with col7:
        cdi_auto2 = st.checkbox("CDI automatico do Bacen", value=cdi_disp2, key="ca2")
        if not cdi_auto2:
            cdi_manual2 = st.number_input("CDI Manual (% a.a.)", min_value=0.0, value=13.75, step=0.01, format="%.4f", key="cm2")
    if st.button("Calcular Breakeven", use_container_width=True, type="primary", key="btn_bk"):
        if pu_compra2<=0 or cmd2<=0 or pu_venda2<=0:
            st.error("Valores devem ser maiores que zero."); st.stop()
        if data_venda2 <= data_compra2:
            st.error("Data de venda deve ser posterior a data de compra."); st.stop()
        du_dec2 = contar_dus(data_compra2, data_venda2, com_feriados=True)
        if cdi_auto2 and cdi_disp2:
            cdi_aa2 = cdi_aa_b2; cdi_dia2 = cdi_dia_b2; fonte2 = cdi_dt_b2.strftime("%d/%m/%Y")
        else:
            cdi_aa2 = cdi_manual2; cdi_dia2 = ((1+cdi_aa2/100)**(1/252)-1)*100; fonte2 = "Manual"
        df2, bk_c2, bk_cmd2 = simular_breakeven_cdi(pu_compra2, pu_venda2, cmd2, cdi_dia2, max_anos2)
        resultado2  = pu_venda2 - pu_compra2
        result_pct2 = (pu_venda2/pu_compra2-1)*100
        des_cmd2    = pu_venda2 - cmd2
        des_pct2    = (pu_venda2/cmd2-1)*100
        cdi_du2     = cdi_dia2/100
        rp2         = (pu_venda2/pu_compra2)-1
        rc2         = (pu_venda2/cmd2)-1
        rcdi2       = (1+cdi_du2)**du_dec2-1
        pct_cdi2     = (rp2/rcdi2*100) if rcdi2!=0 else None
        pct_cdi_cmd2 = (rc2/rcdi2*100) if rcdi2!=0 else None
        st.markdown("---")
        st.markdown("#### Periodo")
        p1,p2,p3,p4 = st.columns(4)
        p1.metric("Data Compra",  data_compra2.strftime("%d/%m/%Y"))
        p2.metric("Data Venda",   data_venda2.strftime("%d/%m/%Y"))
        p3.metric("Dias Uteis",   f"{du_dec2} d.u.")
        p4.metric("Equiv.",       f"~{du_dec2//21} meses", f"{du_dec2/252:.2f} anos")
        st.markdown("---")
        st.markdown("#### Resultados")
        m1,m2,m3,m4 = st.columns(4)
        m1.metric("PU Compra",  f"R$ {pu_compra2:,.4f}")
        m2.metric("CMD",        f"R$ {cmd2:,.4f}")
        m3.metric("PU Mercado", f"R$ {pu_venda2:,.4f}")
        m4.metric("CDI",        f"{cdi_aa2:.4f}% a.a.", f"ref. {fonte2}")
        st.markdown("")
        m5,m6,m7,m8 = st.columns(4)
        m5.metric("Compra vs Saida Mercado",   f"R$ {resultado2:,.4f}", f"{result_pct2:+.4f}%", delta_color="normal")
        m6.metric("Saida Mercado vs CMD",       f"R$ {des_cmd2:,.4f}",  f"{des_pct2:+.4f}%",    delta_color="normal")
        m7.metric("% do CDI (Compra vs Merc)", f"{pct_cdi2:.2f}% do CDI"     if pct_cdi2     is not None else "N/D", f"{du_dec2} d.u. c/ feriados")
        m8.metric("% do CDI (Merc vs CMD)",    f"{pct_cdi_cmd2:.2f}% do CDI" if pct_cdi_cmd2 is not None else "N/D", f"{du_dec2} d.u. c/ feriados")
        st.markdown("---")
        b1,b2 = st.columns(2)
        with b1:
            st.markdown("#### Breakeven PU Compra")
            if bk_c2: st.success(f"{bk_c2} d.u. (~{bk_c2//21} meses / {bk_c2/252:.2f} anos)")
            else: st.error(f"Nao atingido em {max_anos2} anos")
        with b2:
            st.markdown("#### Breakeven CMD")
            if bk_cmd2: st.info(f"{bk_cmd2} d.u. (~{bk_cmd2//21} meses / {bk_cmd2/252:.2f} anos)")
            else: st.error(f"Nao atingido em {max_anos2} anos")
        st.markdown("---")
        fig2 = gerar_grafico_bk_cdi(df2, bk_c2, bk_cmd2, pu_compra2, pu_venda2, cmd2, cdi_aa2)
        st.pyplot(fig2, use_container_width=True)

with aba3:
    st.markdown("### Calculadora de Dias Uteis")
    st.caption("Conta dias uteis entre duas datas com feriados nacionais ANBIMA/B3")
    st.markdown("---")
    c1,c2 = st.columns(2)
    with c1:
        data_ini3 = st.date_input("Data inicial", value=date(2024,1,1), format="DD/MM/YYYY", key="di3")
    with c2:
        data_fim3 = st.date_input("Data final", value=date.today(), format="DD/MM/YYYY", key="df3")
    if st.button("Calcular Dias Uteis", use_container_width=True, type="primary", key="btn_du3"):
        if data_fim3 <= data_ini3:
            st.error("Data final deve ser posterior a data inicial."); st.stop()
        corridos3 = (data_fim3-data_ini3).days
        dus_sem3  = contar_dus(data_ini3, data_fim3, com_feriados=False)
        dus_com3  = contar_dus(data_ini3, data_fim3, com_feriados=True)
        st.markdown("---")
        st.markdown("#### Resultados")
        n1,n2,n3 = st.columns(3)
        n1.metric("Dias Corridos",                str(corridos3))
        n2.metric("Dias Uteis (so fim de semana)", str(dus_sem3))
        n3.metric("Dias Uteis (+ feriados BR)",    str(dus_com3))
        st.markdown("")
        n4,n5 = st.columns(2)
        n4.metric("Equivale a (meses)", f"~{dus_com3//21} meses")
        n5.metric("Equivale a (anos)",  f"{dus_com3/252:.4f} anos (base 252)")
        if data_ini3.year < 2024 or data_fim3.year > 2026:
            st.warning("Feriados cadastrados cobrem 2024-2026.")
        st.markdown("---")
        with st.expander("Feriados nacionais no periodo"):
            fp3 = [f for f in FERIADOS_BR if data_ini3 <= f <= data_fim3]
            if fp3:
                df_fer3 = pd.DataFrame({"Data":[f.strftime("%d/%m/%Y") for f in fp3],"Dia":[f.strftime("%A") for f in fp3]})
                st.dataframe(df_fer3, use_container_width=True, hide_index=True)
            else:
                st.info("Nenhum feriado no periodo.")

st.markdown("---")
st.caption("Troon Capital | CDI: Bacen SGS 4389 e 12 | Taxas: Tesouro Transparente | Feriados: ANBIMA/B3 2024-2026")
