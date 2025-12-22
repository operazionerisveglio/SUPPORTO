"""
BOT SUPPORTO TICKETING - OPERAZIONE RISVEGLIO
==============================================
Bot per la gestione strutturata dei ticket di supporto.

Per avviare: python bot.py
"""

import logging
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ConversationHandler,
    ContextTypes,
    filters
)
import os
from dotenv import load_dotenv
import psycopg2
from psycopg2.extras import RealDictCursor

load_dotenv()

# Configurazione
BOT_TOKEN = os.getenv('SUPPORT_BOT_TOKEN')
DATABASE_URL = os.getenv('DATABASE_URL')
STAFF_GROUP_ID = -3348195812  # Gruppo Staff Operazione Risveglio

# ID moderatori che possono gestire i ticket
SUPPORT_STAFF_IDS = [
    1164635816,  # Admin principale
]

# Logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Stati conversazione
CATEGORY, DESCRIPTION, PRIORITY = range(3)

# Categorie supporto
CATEGORIES = {
    'payment': {'emoji': '💳', 'name': 'Problemi Pagamento', 'priority': 'high'},
    'tech': {'emoji': '🔧', 'name': 'Supporto Tecnico', 'priority': 'normal'},
    'access': {'emoji': '🚪', 'name': 'Problemi Accesso', 'priority': 'high'},
    'content': {'emoji': '📚', 'name': 'Contenuti', 'priority': 'low'},
    'other': {'emoji': '❓', 'name': 'Altro', 'priority': 'normal'},
}

# Priorità
PRIORITIES = {
    'low': {'emoji': '🟢', 'name': 'Bassa', 'response_time': '24 ore'},
    'normal': {'emoji': '🟡', 'name': 'Media', 'response_time': '4 ore'},
    'high': {'emoji': '🟠', 'name': 'Alta', 'response_time': '2 ore'},
    'critical': {'emoji': '🔴', 'name': 'Critica', 'response_time': '30 minuti'},
}


# =============================================================================
# DATABASE
# =============================================================================

def get_connection():
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)


def init_tickets_table():
    """Crea la tabella ticket se non esiste."""
    conn = get_connection()
    cur = conn.cursor()
    
    cur.execute('''
        CREATE TABLE IF NOT EXISTS support_tickets (
            ticket_id SERIAL PRIMARY KEY,
            user_id BIGINT,
            username TEXT,
            first_name TEXT,
            category TEXT,
            description TEXT,
            priority TEXT DEFAULT 'normal',
            status TEXT DEFAULT 'open',
            assigned_to BIGINT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            resolved_at TIMESTAMP,
            resolution_notes TEXT
        )
    ''')
    
    conn.commit()
    conn.close()


def create_ticket(user_id, username, first_name, category, description, priority='normal'):
    """Crea un nuovo ticket e restituisce l'ID."""
    conn = get_connection()
    cur = conn.cursor()
    
    cur.execute('''
        INSERT INTO support_tickets 
        (user_id, username, first_name, category, description, priority)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING ticket_id
    ''', (user_id, username, first_name, category, description, priority))
    
    ticket_id = cur.fetchone()['ticket_id']
    
    conn.commit()
    conn.close()
    
    return ticket_id


def get_ticket(ticket_id):
    """Recupera un ticket."""
    conn = get_connection()
    cur = conn.cursor()
    
    cur.execute('SELECT * FROM support_tickets WHERE ticket_id = %s', (ticket_id,))
    result = cur.fetchone()
    
    conn.close()
    return dict(result) if result else None


def get_user_tickets(user_id, status='open'):
    """Recupera i ticket di un utente."""
    conn = get_connection()
    cur = conn.cursor()
    
    cur.execute('''
        SELECT * FROM support_tickets 
        WHERE user_id = %s AND status = %s
        ORDER BY created_at DESC
    ''', (user_id, status))
    
    results = cur.fetchall()
    conn.close()
    
    return [dict(r) for r in results]


def get_all_open_tickets():
    """Recupera tutti i ticket aperti."""
    conn = get_connection()
    cur = conn.cursor()
    
    cur.execute('''
        SELECT * FROM support_tickets 
        WHERE status = 'open'
        ORDER BY 
            CASE priority 
                WHEN 'critical' THEN 1 
                WHEN 'high' THEN 2 
                WHEN 'normal' THEN 3 
                WHEN 'low' THEN 4 
            END,
            created_at ASC
    ''')
    
    results = cur.fetchall()
    conn.close()
    
    return [dict(r) for r in results]


def update_ticket_status(ticket_id, status, resolution_notes=None):
    """Aggiorna lo stato di un ticket."""
    conn = get_connection()
    cur = conn.cursor()
    
    if status == 'closed':
        cur.execute('''
            UPDATE support_tickets SET 
                status = %s, 
                resolved_at = CURRENT_TIMESTAMP,
                resolution_notes = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE ticket_id = %s
        ''', (status, resolution_notes, ticket_id))
    else:
        cur.execute('''
            UPDATE support_tickets SET 
                status = %s, 
                updated_at = CURRENT_TIMESTAMP
            WHERE ticket_id = %s
        ''', (status, ticket_id))
    
    conn.commit()
    conn.close()


def assign_ticket(ticket_id, staff_id):
    """Assegna un ticket a un membro dello staff."""
    conn = get_connection()
    cur = conn.cursor()
    
    cur.execute('''
        UPDATE support_tickets SET 
            assigned_to = %s, 
            status = 'in_progress',
            updated_at = CURRENT_TIMESTAMP
        WHERE ticket_id = %s
    ''', (staff_id, ticket_id))
    
    conn.commit()
    conn.close()


# =============================================================================
# HANDLER UTENTE
# =============================================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Comando /start - Menu principale supporto."""
    user = update.effective_user
    
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🎫 Apri Nuovo Ticket", callback_data='new_ticket')],
        [InlineKeyboardButton("📋 I Miei Ticket", callback_data='my_tickets')],
        [InlineKeyboardButton("❓ FAQ", callback_data='faq')],
    ])
    
    await update.message.reply_text(
        f"👋 Ciao {user.first_name}!\n\n"
        "Sono il bot di supporto di *Operazione Risveglio*.\n\n"
        "Come posso aiutarti?",
        parse_mode='Markdown',
        reply_markup=keyboard
    )


async def new_ticket_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Inizia la creazione di un nuovo ticket."""
    query = update.callback_query
    await query.answer()
    
    # Mostra le categorie
    keyboard = []
    for cat_id, cat_data in CATEGORIES.items():
        keyboard.append([InlineKeyboardButton(
            f"{cat_data['emoji']} {cat_data['name']}",
            callback_data=f'cat_{cat_id}'
        )])
    keyboard.append([InlineKeyboardButton("❌ Annulla", callback_data='cancel')])
    
    await query.edit_message_text(
        "🎫 *NUOVO TICKET DI SUPPORTO*\n\n"
        "Seleziona la categoria del tuo problema:",
        parse_mode='Markdown',
        reply_markup=InlineKeyboardMarkup(keyboard)
    )
    
    return CATEGORY


async def category_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """L'utente ha selezionato una categoria."""
    query = update.callback_query
    await query.answer()
    
    category = query.data.replace('cat_', '')
    context.user_data['ticket_category'] = category
    
    cat_info = CATEGORIES[category]
    
    await query.edit_message_text(
        f"📝 *Categoria:* {cat_info['emoji']} {cat_info['name']}\n\n"
        "Ora descrivi il tuo problema in dettaglio.\n\n"
        "Includi:\n"
        "• Cosa stavi facendo quando è successo\n"
        "• Quale errore o problema riscontri\n"
        "• Dispositivo/app che stai usando\n\n"
        "Scrivi la descrizione qui sotto:",
        parse_mode='Markdown'
    )
    
    return DESCRIPTION


async def description_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """L'utente ha inviato la descrizione."""
    user = update.effective_user
    description = update.message.text
    category = context.user_data.get('ticket_category', 'other')
    
    # Usa la priorità predefinita della categoria
    priority = CATEGORIES[category]['priority']
    
    # Crea il ticket
    ticket_id = create_ticket(
        user_id=user.id,
        username=user.username,
        first_name=user.first_name,
        category=category,
        description=description,
        priority=priority
    )
    
    cat_info = CATEGORIES[category]
    pri_info = PRIORITIES[priority]
    
    # Conferma all'utente
    await update.message.reply_text(
        f"✅ *TICKET #{ticket_id} CREATO*\n\n"
        f"📁 Categoria: {cat_info['emoji']} {cat_info['name']}\n"
        f"🎯 Priorità: {pri_info['emoji']} {pri_info['name']}\n"
        f"⏰ Tempo risposta stimato: {pri_info['response_time']}\n\n"
        "Ti contatteremo al più presto!\n\n"
        "Usa /start per tornare al menu.",
        parse_mode='Markdown'
    )
    
    # Notifica lo staff
    await notify_staff_new_ticket(context, ticket_id, user, category, description, priority)
    
    context.user_data.clear()
    return ConversationHandler.END


async def notify_staff_new_ticket(context, ticket_id, user, category, description, priority):
    """Notifica lo staff di un nuovo ticket."""
    cat_info = CATEGORIES[category]
    pri_info = PRIORITIES[priority]
    
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("👀 Prendi in carico", callback_data=f'take_{ticket_id}'),
            InlineKeyboardButton("📞 Contatta", callback_data=f'contact_{ticket_id}')
        ],
        [InlineKeyboardButton("✅ Risolto", callback_data=f'resolve_{ticket_id}')]
    ])
    
    try:
        await context.bot.send_message(
            chat_id=STAFF_GROUP_ID,
            text=(
                f"🎫 *NUOVO TICKET #{ticket_id}*\n\n"
                f"👤 Utente: @{user.username or user.first_name}\n"
                f"📁 Categoria: {cat_info['emoji']} {cat_info['name']}\n"
                f"🎯 Priorità: {pri_info['emoji']} {pri_info['name']}\n"
                f"⏰ Tempo risposta: {pri_info['response_time']}\n\n"
                f"📝 *Descrizione:*\n{description[:500]}"
            ),
            parse_mode='Markdown',
            reply_markup=keyboard
        )
    except Exception as e:
        logger.error(f"Errore notifica staff: {e}")


async def my_tickets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Mostra i ticket dell'utente."""
    query = update.callback_query
    await query.answer()
    
    user = update.effective_user
    tickets = get_user_tickets(user.id)
    
    if not tickets:
        await query.edit_message_text(
            "📋 Non hai ticket aperti al momento.\n\n"
            "Usa il pulsante per aprirne uno nuovo.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🎫 Apri Nuovo Ticket", callback_data='new_ticket')],
                [InlineKeyboardButton("🔙 Indietro", callback_data='back_to_menu')]
            ])
        )
        return
    
    text = "📋 *I TUOI TICKET APERTI*\n\n"
    
    for t in tickets:
        cat_info = CATEGORIES.get(t['category'], CATEGORIES['other'])
        status_emoji = "🟢" if t['status'] == 'open' else "🔵"
        
        text += (
            f"{status_emoji} *#{t['ticket_id']}* - {cat_info['name']}\n"
            f"   📅 {t['created_at'].strftime('%d/%m/%Y %H:%M')}\n\n"
        )
    
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🎫 Apri Nuovo Ticket", callback_data='new_ticket')],
        [InlineKeyboardButton("🔙 Indietro", callback_data='back_to_menu')]
    ])
    
    await query.edit_message_text(text, parse_mode='Markdown', reply_markup=keyboard)


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Annulla la creazione del ticket."""
    query = update.callback_query
    await query.answer()
    
    context.user_data.clear()
    
    await query.edit_message_text(
        "❌ Creazione ticket annullata.\n\n"
        "Usa /start per tornare al menu."
    )
    
    return ConversationHandler.END


async def back_to_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Torna al menu principale."""
    query = update.callback_query
    await query.answer()
    
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🎫 Apri Nuovo Ticket", callback_data='new_ticket')],
        [InlineKeyboardButton("📋 I Miei Ticket", callback_data='my_tickets')],
        [InlineKeyboardButton("❓ FAQ", callback_data='faq')],
    ])
    
    await query.edit_message_text(
        "Come posso aiutarti?",
        reply_markup=keyboard
    )


async def show_faq(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Mostra le FAQ."""
    query = update.callback_query
    await query.answer()
    
    faq_text = """
❓ *DOMANDE FREQUENTI*

*🔧 PROBLEMI TECNICI*

*Q: L'app non si avvia, cosa faccio?*
R: Prova a chiudere completamente l'app e riaprirla. Se persiste, riavvia il dispositivo.

*Q: Il dispositivo non si connette*
R: Verifica che il Bluetooth sia attivo e che il dispositivo sia carico.

*💳 PAGAMENTI*

*Q: Il pagamento è stato rifiutato*
R: Verifica i dati della carta e il saldo disponibile. Prova con un'altra carta se il problema persiste.

*Q: Come annullo l'abbonamento?*
R: Apri un ticket nella categoria "Pagamenti" e ti guideremo nella procedura.

*🚪 ACCESSO*

*Q: Non riesco ad accedere ai gruppi*
R: Verifica che l'abbonamento sia attivo. Se lo è, apri un ticket "Problemi Accesso".

*📚 CONTENUTI*

*Q: Dove trovo i manuali?*
R: Tutti i manuali sono nella Biblioteca Digitale, accessibile dall'Hub principale.

━━━━━━━━━━━━━━━━
*Non hai trovato risposta?*
Apri un ticket e ti aiuteremo! 🎫
"""
    
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🎫 Apri Ticket", callback_data='new_ticket')],
        [InlineKeyboardButton("🔙 Indietro", callback_data='back_to_menu')]
    ])
    
    await query.edit_message_text(faq_text, parse_mode='Markdown', reply_markup=keyboard)


# =============================================================================
# HANDLER STAFF
# =============================================================================

async def staff_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Gestisce le azioni dello staff sui ticket."""
    query = update.callback_query
    await query.answer()
    
    user = update.effective_user
    
    if user.id not in SUPPORT_STAFF_IDS:
        await query.answer("Non hai i permessi per questa azione.", show_alert=True)
        return
    
    data = query.data
    ticket_id = int(data.split('_')[1])
    ticket = get_ticket(ticket_id)
    
    if not ticket:
        await query.answer("Ticket non trovato.", show_alert=True)
        return
    
    if data.startswith('take_'):
        assign_ticket(ticket_id, user.id)
        await query.edit_message_text(
            query.message.text + f"\n\n✅ *Preso in carico da @{user.username}*",
            parse_mode='Markdown'
        )
        
        # Notifica l'utente
        try:
            await context.bot.send_message(
                chat_id=ticket['user_id'],
                text=(
                    f"🔔 *Aggiornamento Ticket #{ticket_id}*\n\n"
                    "Un membro del nostro team sta lavorando sulla tua richiesta.\n"
                    "Ti contatteremo presto!"
                ),
                parse_mode='Markdown'
            )
        except:
            pass
    
    elif data.startswith('resolve_'):
        update_ticket_status(ticket_id, 'closed')
        await query.edit_message_text(
            query.message.text + f"\n\n✅ *RISOLTO da @{user.username}*",
            parse_mode='Markdown'
        )
        
        # Notifica l'utente
        try:
            await context.bot.send_message(
                chat_id=ticket['user_id'],
                text=(
                    f"✅ *Ticket #{ticket_id} Risolto*\n\n"
                    "Il tuo problema è stato risolto!\n\n"
                    "Se hai ancora bisogno di aiuto, apri un nuovo ticket con /start."
                ),
                parse_mode='Markdown'
            )
        except:
            pass
    
    elif data.startswith('contact_'):
        # Fornisce il link per contattare l'utente
        if ticket['username']:
            await query.answer(f"Contatta: @{ticket['username']}", show_alert=True)
        else:
            await query.answer(f"User ID: {ticket['user_id']}", show_alert=True)


async def staff_list_tickets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Comando /tickets - Lista ticket aperti (solo staff)."""
    user = update.effective_user
    
    if user.id not in SUPPORT_STAFF_IDS:
        return
    
    tickets = get_all_open_tickets()
    
    if not tickets:
        await update.message.reply_text("✅ Nessun ticket aperto!")
        return
    
    text = "🎫 *TICKET APERTI*\n\n"
    
    for t in tickets[:15]:  # Max 15
        cat_info = CATEGORIES.get(t['category'], CATEGORIES['other'])
        pri_info = PRIORITIES.get(t['priority'], PRIORITIES['normal'])
        
        text += (
            f"{pri_info['emoji']} *#{t['ticket_id']}* - {cat_info['name']}\n"
            f"   👤 @{t['username'] or t['first_name']}\n"
            f"   📅 {t['created_at'].strftime('%d/%m %H:%M')}\n\n"
        )
    
    await update.message.reply_text(text, parse_mode='Markdown')


# =============================================================================
# MAIN
# =============================================================================

def main():
    """Avvia il bot supporto."""
    init_tickets_table()
    logger.info("Tabella ticket inizializzata")
    
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Conversation handler per creazione ticket
    conv_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(new_ticket_start, pattern='^new_ticket$')],
        states={
            CATEGORY: [CallbackQueryHandler(category_selected, pattern='^cat_')],
            DESCRIPTION: [MessageHandler(filters.TEXT & ~filters.COMMAND, description_received)],
        },
        fallbacks=[
            CallbackQueryHandler(cancel, pattern='^cancel$'),
            CommandHandler('cancel', lambda u, c: ConversationHandler.END)
        ],
    )
    
    # Handler
    application.add_handler(CommandHandler('start', start))
    application.add_handler(CommandHandler('tickets', staff_list_tickets))
    application.add_handler(conv_handler)
    application.add_handler(CallbackQueryHandler(my_tickets, pattern='^my_tickets$'))
    application.add_handler(CallbackQueryHandler(back_to_menu, pattern='^back_to_menu$'))
    application.add_handler(CallbackQueryHandler(show_faq, pattern='^faq$'))
    application.add_handler(CallbackQueryHandler(staff_callback, pattern='^(take|resolve|contact)_'))
    
    logger.info("Bot Supporto avviato!")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()
