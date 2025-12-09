import streamlit as st
import pandas as pd
from datetime import datetime
import time
import os
import re 
from io import BytesIO 

# Tenta importar reportlab para gerar PDF. 
try:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet
    HAS_REPORTLAB = True
except ImportError:
    HAS_REPORTLAB = False

# --- CONFIGURAÇÃO DA PÁGINA ---
st.set_page_config(
    page_title="Gestão de Expedição",
    page_icon="📦",
    layout="wide"
)

# --- ARQUIVOS DE DADOS ---
DATA_FILE = "dados_expedicao.csv"
USERS_FILE = "usuarios.csv"

# --- FUNÇÕES DE USUÁRIOS (SISTEMA ADMIN) ---

def load_users():
    """Carrega os usuários do CSV ou cria APENAS o admin padrão."""
    if os.path.exists(USERS_FILE):
        # Lê como string para garantir que senhas numéricas (ex: "1234") não quebrem
        return pd.read_csv(USERS_FILE, dtype=str) 
    else:
        # INÍCIO LIMPO: Apenas o Master existe inicialmente
        df_users = pd.DataFrame([
            {"username": "admin", "password": "admin123", "name": "Administrador Master", "role": "admin"}
        ])
        save_users(df_users)
        return df_users

def save_users(df):
    """Salva o DataFrame de usuários no arquivo CSV."""
    df.to_csv(USERS_FILE, index=False)

def check_login():
    """Verifica as credenciais contra o arquivo de usuários."""
    df_users = load_users()
    
    # Tratamento de erro: garante que a coluna username seja string e minúscula para comparação
    if not df_users.empty and 'username' in df_users.columns:
        df_users['username_clean'] = df_users['username'].astype(str).str.lower().str.strip()
    
    # Normaliza o que foi digitado pelo usuário
    username_input = st.session_state.login_user.lower().strip()
    password_input = st.session_state.login_pass.strip()
    
    # Busca correspondência exata
    user_match = df_users[
        (df_users['username_clean'] == username_input) & 
        (df_users['password'] == password_input)
    ]
    
    if not user_match.empty:
        st.session_state.logged_in = True
        st.session_state.current_user = user_match.iloc[0]['name']
        st.session_state.current_role = user_match.iloc[0]['role']
        st.session_state.current_username = username_input
        st.toast(f"Bem-vindo, {st.session_state.current_user}!", icon="👋")
    else:
        st.session_state.login_error = "Usuário ou senha incorretos."

def logout():
    """Realiza o logout do usuário."""
    st.session_state.logged_in = False
    st.session_state.current_user = None
    st.session_state.current_role = None
    st.rerun()

# --- FUNÇÕES DE EXPEDIÇÃO (LÓGICA PRINCIPAL) ---

def load_data():
    if os.path.exists(DATA_FILE):
        try:
            df = pd.read_csv(DATA_FILE)
            if 'posting_date' in df.columns:
                df['posting_date'] = pd.to_datetime(df['posting_date'], errors='coerce')
            if 'collected_at' in df.columns:
                df['collected_at'] = pd.to_datetime(df['collected_at'], errors='coerce')
            return df
        except Exception as e:
            st.error(f"Erro ao ler arquivo: {e}")
    
    return pd.DataFrame(columns=[
        "id", "tracking_id", "carrier", "posting_date", 
        "operator", "collection_number", "status", 
        "created_at", "collected_at", "collector_name", "delivery_operator"
    ])

def save_data(df):
    df.to_csv(DATA_FILE, index=False)

def detect_carrier_from_tracking(tracking_id):
    if not tracking_id: return None
    tid = tracking_id.upper().strip()
    
    if re.match(r"^[A-Z]{2}\d{9}[A-Z]{2}$", tid): return "Correios"
    if tid.startswith("TBA") or tid.startswith("TBC") or tid.startswith("TBM") or tid.startswith("AMZB"): return "Amazon"
    if tid.startswith("GSH"): return "Shein Imille"
    if tid.startswith("BR") and len(tid) > 10 and re.match(r"^BR\d+", tid): return "Shopee Express"
    if tid.startswith("MLB") or tid.startswith("QM") or tid.startswith("QB"): return "Coleta do ML"
    if re.match(r"^\d{9}-\d{2}$", tid): return "Magalu"
    if re.match(r"^4\d{10}$", tid): return "Coleta do ML" 
    return None

def get_next_collection_number(carrier_name):
    if not carrier_name: return "1ª"
    df = st.session_state.df_shipments
    if df.empty: return "1ª"

    today = datetime.now().date()
    mask_collected = (
        (df['carrier'] == carrier_name) & 
        (df['status'] == 'Coletado e Auditado') & 
        (df['collected_at'].notna())
    )
    df_collected = df[mask_collected].copy()
    if df_collected.empty: return "1ª"

    df_collected['date_only'] = df_collected['collected_at'].dt.date
    today_collections = df_collected[df_collected['date_only'] == today]
    return f"{today_collections['collected_at'].nunique() + 1}ª"

def update_collection_suggestion():
    carrier = st.session_state.get("widget_carrier", "Correios")
    st.session_state.widget_collection_num = get_next_collection_number(carrier)

def auto_select_carrier():
    current_tracking = st.session_state.widget_tracking
    detected = detect_carrier_from_tracking(current_tracking)
    if detected:
        st.session_state.widget_carrier = detected
        update_collection_suggestion()

def add_shipment(tracking, carrier, post_date, operator, collection_num):
    post_date_formatted = pd.to_datetime(post_date)
    new_row = pd.DataFrame([{
        "id": len(st.session_state.df_shipments) + 1,
        "tracking_id": tracking,
        "carrier": carrier,
        "posting_date": post_date_formatted,
        "operator": operator,
        "collection_number": collection_num,
        "status": "Pronto para Coleta",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "collected_at": None,
        "collector_name": None,
        "delivery_operator": None
    }])
    
    if st.session_state.df_shipments.empty:
         st.session_state.df_shipments = new_row
    else:
         st.session_state.df_shipments = pd.concat([st.session_state.df_shipments, new_row], ignore_index=True)
    save_data(st.session_state.df_shipments)

def generate_pdf_report(df_subset, carrier, collector, doc, delivery_op):
    if not HAS_REPORTLAB: return None
    buffer = BytesIO()
    doc_pdf = SimpleDocTemplate(buffer, pagesize=A4)
    elements = []
    styles = getSampleStyleSheet()
    
    elements.append(Paragraph(f"Comprovante de Coleta - {carrier}", styles['Title']))
    elements.append(Spacer(1, 12))
    dt_now = datetime.now().strftime("%d/%m/%Y %H:%M")
    meta_text = f"<b>Data:</b> {dt_now}<br/><b>Coletor:</b> {collector} ({doc})<br/><b>Entregue por:</b> {delivery_op}<br/><b>Qtd:</b> {len(df_subset)}"
    elements.append(Paragraph(meta_text, styles['Normal']))
    elements.append(Spacer(1, 12))
    
    data = [['Seq', 'Rastreio', 'Data Postagem', 'Ciclo']]
    for i, row in enumerate(df_subset.itertuples(), 1):
        post_date = row.posting_date.strftime("%d/%m/%Y") if pd.notnull(row.posting_date) else "-"
        data.append([str(i), row.tracking_id, post_date, str(row.collection_number)])
        
    table = Table(data, colWidths=[40, 250, 100, 80])
    table.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.darkblue), ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke), ('ALIGN', (0, 0), (-1, -1), 'CENTER'), ('GRID', (0, 0), (-1, -1), 1, colors.black)]))
    elements.append(table)
    elements.append(Spacer(1, 24))
    elements.append(Paragraph(f"Assinatura: ___________________ ({collector})", styles['Normal']))
    doc_pdf.build(elements)
    buffer.seek(0)
    return buffer

def finalize_collection(carrier_name, collector, doc_id, del_operator):
    timestamp = datetime.now()
    df = st.session_state.df_shipments
    mask = (df['carrier'] == carrier_name) & (df['status'] == "Pronto para Coleta")
    df_finalized = df[mask].copy()
    count = df_finalized.shape[0]
    
    if count > 0:
        df.loc[mask, 'status'] = "Coletado e Auditado"
        df.loc[mask, 'collected_at'] = timestamp
        df.loc[mask, 'collector_name'] = collector
        df.loc[mask, 'delivery_operator'] = del_operator
        st.session_state.df_shipments = df
        save_data(df)
    return count, df_finalized

# --- CALLBACKS ---
def click_add_shipment():
    current_tracking = st.session_state.get("widget_tracking", "").strip()
    current_carrier = st.session_state.get("widget_carrier")
    current_collection = st.session_state.get("widget_collection_num")
    current_operator = st.session_state.current_user
    current_date = st.session_state.get("widget_posting_date")

    if not current_tracking or not current_collection or not current_date:
        st.session_state['msg_type'] = 'error'
        st.session_state['msg_content'] = "Preencha todos os campos."
        return

    df = st.session_state.df_shipments
    if not df.empty and current_tracking in df['tracking_id'].values:
        st.session_state['msg_type'] = 'error'
        st.session_state['msg_content'] = "Erro: Rastreio duplicado!"
        return

    add_shipment(current_tracking, current_carrier, current_date, current_operator, current_collection)
    st.session_state['msg_type'] = 'success'
    st.session_state['msg_content'] = f"Envio {current_tracking} registrado!"
    st.session_state.widget_tracking = ""

# --- INICIALIZAÇÃO DE ESTADO ---
if "logged_in" not in st.session_state: st.session_state.logged_in = False
if 'df_shipments' not in st.session_state: st.session_state.df_shipments = load_data()
if 'last_pdf' not in st.session_state: st.session_state.last_pdf = None

# =========================================================
# FLUXO DA APLICAÇÃO
# =========================================================

# 1. TELA DE LOGIN
if not st.session_state.logged_in:
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        st.title("🔐 Login de Acesso")
        with st.form("login_form"):
            st.text_input("Usuário", key="login_user")
            st.text_input("Senha", type="password", key="login_pass")
            if "login_error" in st.session_state:
                st.error(st.session_state.login_error)
                del st.session_state.login_error
            st.form_submit_button("Entrar", on_click=check_login)
    st.stop() # Para a execução aqui se não logado

# 2. SISTEMA PRINCIPAL (PÓS-LOGIN)
current_user = st.session_state.current_user
current_role = st.session_state.get('current_role', 'user')

# --- BARRA LATERAL ---
with st.sidebar:
    st.title("Menu")
    st.write(f"👤 **{current_user}** ({current_role})")
    
    # Navegação (Apenas para Admin)
    page_selection = "Expedição" # Padrão
    if current_role == 'admin':
        page_selection = st.radio("Ir para:", ["Expedição", "⚙️ Gestão de Usuários"])
    
    if st.button("Sair / Logout"):
        logout()
        
    st.divider()
    
    if page_selection == "Expedição":
        if st.session_state.last_pdf:
            st.success("📄 PDF Pronto!")
            st.download_button("Baixar PDF", data=st.session_state.last_pdf, file_name=st.session_state.last_pdf_name, mime='application/pdf')
        
        st.info("ℹ️ Dados salvos localmente.")
        if st.button("Recarregar Dados"):
            st.session_state.df_shipments = load_data()
            st.rerun()

# --- PÁGINA: GESTÃO DE USUÁRIOS (ADMIN) ---
if page_selection == "⚙️ Gestão de Usuários":
    st.title("⚙️ Painel do Usuário Master")
    st.markdown("Aqui você pode cadastrar novos operadores, alterar senhas e remover acessos.")
    
    df_users = load_users()
    
    col_add, col_list = st.columns([1, 2])
    
    with col_add:
        st.subheader("Novo Usuário")
        with st.form("add_user_form"):
            new_user = st.text_input("Login (ex: marcos)")
            new_pass = st.text_input("Senha", type="password")
            new_name = st.text_input("Nome Completo")
            new_role = st.selectbox("Permissão", ["user", "admin"])
            
            if st.form_submit_button("Cadastrar"):
                if new_user and new_pass and new_name:
                    # Normaliza para minúsculo ao criar para evitar erros de login
                    new_user_clean = new_user.lower().strip()
                    
                    # Verifica se já existe
                    user_exists = False
                    if not df_users.empty and 'username' in df_users.columns:
                        existing_usernames = df_users['username'].astype(str).str.lower().str.strip().values
                        if new_user_clean in existing_usernames:
                            user_exists = True
                            
                    if user_exists:
                        st.error(f"Erro: O usuário '{new_user_clean}' já existe!")
                    else:
                        new_row = pd.DataFrame([{"username": new_user_clean, "password": new_pass, "name": new_name, "role": new_role}])
                        if df_users.empty:
                            df_users = new_row
                        else:
                            df_users = pd.concat([df_users, new_row], ignore_index=True)
                        save_users(df_users)
                        st.success(f"Usuário {new_name} criado com sucesso!")
                        time.sleep(1)
                        st.rerun()
                else:
                    st.error("Preencha todos os campos.")

    with col_list:
        st.subheader("Usuários Ativos")
        
        # Editor de Usuários (Permite editar senha/nome direto na tabela)
        edited_users = st.data_editor(
            df_users, 
            num_rows="dynamic",
            column_config={
                "username": st.column_config.TextColumn("Login", disabled=True),
                "password": st.column_config.TextColumn("Senha"),
                "name": "Nome",
                "role": st.column_config.SelectboxColumn("Permissão", options=["user", "admin"])
            },
            key="user_editor"
        )
        
        # Salvar edições na tabela de usuários
        if not edited_users.equals(df_users):
            save_users(edited_users)
            st.toast("Alterações de usuários salvas!", icon="💾")
            time.sleep(1)

# --- PÁGINA: EXPEDIÇÃO (PADRÃO) ---
elif page_selection == "Expedição":
    st.title("📦 Controle de Expedição")
    
    # Mensagens de Feedback
    if 'msg_content' in st.session_state and st.session_state['msg_content']:
        if st.session_state['msg_type'] == 'error': st.error(st.session_state['msg_content'])
        else: st.success(st.session_state['msg_content'])
        st.session_state['msg_content'] = None

    if st.session_state.get('trigger_collection_update'):
        update_collection_suggestion()
        st.session_state['trigger_collection_update'] = False

    # Formulário
    with st.container(border=True):
        st.subheader("Registrar Envio")
        c1, c2, c3, c4, c5 = st.columns(5)
        
        tracking_id = c1.text_input("ID Rastreio", key="widget_tracking", on_change=auto_select_carrier)
        carrier_options = ["Correios", "Coleta do ML", "Flex", "Amazon", "Magalu", "Shein Imille", "Shopee Express", "Outra"]
        carrier = c2.selectbox("Transp.", carrier_options, key="widget_carrier", on_change=update_collection_suggestion)
        posting_date = c3.date_input("Data Postagem", value=datetime.today(), key="widget_posting_date", format="DD/MM/YYYY")
        
        c4.text_input("Operador", value=current_user, disabled=True)
        
        if 'widget_collection_num' not in st.session_state:
            st.session_state.widget_collection_num = get_next_collection_number(carrier_options[0])
        collection_num = c5.text_input("Coleta (Auto)", key="widget_collection_num")

        st.button("Adicionar", type="primary", use_container_width=True, on_click=click_add_shipment)

    # Painel de Coletas
    st.divider()
    st.subheader("Coletas Pendentes")
    if not HAS_REPORTLAB: st.warning("Instale 'reportlab' para gerar PDF.")
    
    df_all = st.session_state.df_shipments
    if not df_all.empty:
        df_ready = df_all[df_all['status'] == "Pronto para Coleta"]
        if not df_ready.empty:
            counts = df_ready['carrier'].value_counts()
            cols = st.columns(len(counts))
            for idx, (carrier_name, count) in enumerate(counts.items()):
                with cols[idx]:
                    with st.container(border=True):
                        st.metric(label=carrier_name, value=f"{count} pcts")
                        if st.button(f"Fechar", key=f"btn_{carrier_name}"):
                            st.session_state[f'audit_modal_{carrier_name}'] = True

            for carrier_name in counts.index:
                if st.session_state.get(f'audit_modal_{carrier_name}'):
                    st.warning(f"Fechando: **{carrier_name}**")
                    with st.form(key=f"audit_form_{carrier_name}"):
                        c_a, c_b = st.columns(2)
                        collector_input = c_a.text_input("Motorista")
                        doc_input = c_b.text_input("RG/Doc")
                        if st.form_submit_button("Confirmar e Gerar PDF"):
                            if collector_input:
                                total, df_finalized = finalize_collection(carrier_name, collector_input, doc_input, current_user)
                                if total > 0 and HAS_REPORTLAB:
                                    pdf_data = generate_pdf_report(df_finalized, carrier_name, collector_input, doc_input, current_user)
                                    st.session_state.last_pdf = pdf_data
                                    st.session_state.last_pdf_name = f"comprovante_{carrier_name}.pdf"
                                st.session_state[f'audit_modal_{carrier_name}'] = False
                                st.session_state['trigger_collection_update'] = True
                                st.rerun()
                            else: st.error("Motorista obrigatório")
                    if st.button("Cancelar", key=f"c_{carrier_name}"):
                        st.session_state[f'audit_modal_{carrier_name}'] = False
                        st.rerun()
        else:
            st.info("Nada pendente.")

        # Tabela Geral
        st.subheader("Histórico")
        if 'posting_date' in df_all.columns: df_all['posting_date'] = pd.to_datetime(df_all['posting_date'], errors='coerce')
        
        edited_df = st.data_editor(
            df_all.sort_values(by="created_at", ascending=False),
            use_container_width=True,
            num_rows="dynamic",
            key="editor_shipments",
            column_config={
                "created_at": st.column_config.DatetimeColumn("Criação", disabled=True),
                "status": st.column_config.SelectboxColumn("Status", options=["Pronto para Coleta", "Coletado e Auditado", "Cancelado"]),
                "carrier": st.column_config.SelectboxColumn("Transp.", options=carrier_options),
                "posting_date": st.column_config.DateColumn("Postagem", format="DD/MM/YYYY"),
                "id": st.column_config.NumberColumn("ID", disabled=True)
            }
        )
        if not edited_df.equals(df_all):
            st.session_state.df_shipments = edited_df
            save_data(edited_df)
    else:
        st.info("Sem dados.")