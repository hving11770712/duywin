import asyncio
from telegram import Update
from telegram.ext import ContextTypes
from lenh.monitor_csv_and_notify import monitor_csv_and_notify
from lenh.config import db, remove_from_old_model, logger, ACCOUNT_FILE, model_users, running_tasks, SUPPORT_LINK, check_ban, escape_markdown_safe, update_model_expiry
from datetime import datetime

async def modelbasic_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Xử lý lệnh /modelbasic để kích hoạt Model Basic."""
    user = update.message.from_user
    user_id = user.id
    chat_id = update.message.chat_id
    username = user.username.lstrip('@') if user.username else f"ID_{user_id}"
    safe_username = escape_markdown_safe(username)

    try:
        # Kiểm tra nếu người dùng bị cấm
        if await check_ban(update, context):
            logger.warning(f"User @{username} (user_id: {user_id}) bị cấm, không thể sử dụng /modelbasic")
            await update.message.reply_text(
                f"🔒 *DuyWin*: Tài khoản của bạn đã bị khóa\\! Liên hệ hỗ trợ: {escape_markdown_safe(SUPPORT_LINK)}",
                parse_mode="MarkdownV2"
            )
            return

        # Tải dữ liệu tài khoản
        accounts = db.load_json(ACCOUNT_FILE)
        account_key = str(user_id)

        if account_key not in accounts:
            logger.warning(f"Tài khoản user_id: {user_id} (@{username}) chưa đăng ký")
            await update.message.reply_text(
                f"❌ *DuyWin*: Tài khoản của bạn chưa được đăng ký\\! Hãy sử dụng /start để đăng ký\\.",
                parse_mode="MarkdownV2"
            )
            return

        # Kiểm tra chat_id có khớp không
        if accounts[account_key].get("chat_id") and accounts[account_key]["chat_id"] != chat_id:
            logger.warning(f"Chat_id {chat_id} không khớp với chat_id đã đăng ký {accounts[account_key]['chat_id']} cho user_id {user_id}")
            await update.message.reply_text(
                f"❌ *DuyWin*: Bạn chỉ có thể sử dụng lệnh này từ chat đã đăng ký\\. Liên hệ hỗ trợ: {escape_markdown_safe(SUPPORT_LINK)}",
                parse_mode="MarkdownV2"
            )
            return

        user_info = accounts[account_key]
        if "model" not in user_info:
            user_info["model"] = []
        if "model_expiry" not in user_info:
            user_info["model_expiry"] = {}

        # Kiểm tra quyền truy cập Model Basic
        if "basic" not in user_info["model"]:
            logger.warning(f"User @{username} (user_id: {user_id}) không có quyền truy cập Model Basic")
            await update.message.reply_text(
                f"❌ *DuyWin*: Bạn cần mua Model Basic bằng /buymodel basic hoặc sử dụng key\\!",
                parse_mode="MarkdownV2"
            )
            return

        # Kiểm tra thời hạn
        expiry = user_info["model_expiry"].get("basic")
        now = datetime.now()
        if expiry:
            try:
                expiry_date = datetime.strptime(expiry, "%Y-%m-%d %H:%M:%S")
                if expiry_date < now:
                    logger.warning(f"Model Basic của user @{username} (user_id: {user_id}) đã hết hạn vào {expiry}")
                    await update.message.reply_text(
                        f"❌ *DuyWin*: Model Basic của bạn đã hết hạn\\! Mua lại bằng /buymodel basic\\.",
                        parse_mode="MarkdownV2"
                    )
                    return
            except ValueError:
                logger.error(f"Thời hạn không hợp lệ cho model basic của @{username} (user_id: {user_id}): {expiry}")
                await update.message.reply_text(
                    f"❌ *DuyWin*: Lỗi dữ liệu thời hạn model\\. Liên hệ hỗ trợ: {escape_markdown_safe(SUPPORT_LINK)}",
                    parse_mode="MarkdownV2"
                )
                return

        # Cập nhật taikhoan.json
        if "basic" not in user_info["model"]:
            user_info["model"].append("basic")
            user_info["model_expiry"]["basic"] = update_model_expiry(user_info, "basic", 30)  # Mặc định 30 ngày
            db.save_json(ACCOUNT_FILE, accounts)
            logger.info(f"Đã thêm model basic và expiry vào taikhoan.json cho user @{username} (user_id: {user_id})")

        # Xóa khỏi model khác và thêm vào model_users['basic']
        remove_from_old_model(chat_id, current_model="basic")
        model_users.setdefault("basic", set()).add(chat_id)
        logger.info(f"Đã thêm chat_id {chat_id} vào model_users['basic']. Danh sách hiện tại: {model_users['basic']}")

        # Kiểm tra và khởi động task
        if "basic" not in running_tasks or running_tasks["basic"].done():
            running_tasks["basic"] = asyncio.create_task(monitor_csv_and_notify(context.bot, "basic"))
            logger.info(f"Đã khởi động task mới cho model basic")
        else:
            logger.info(f"Task cho model basic đã tồn tại và đang chạy: {running_tasks['basic']}")

        # Gửi thông báo thành công
        success_message = escape_markdown_safe("Bạn đã tham gia Model Basic! Bạn sẽ nhận được dự đoán từ bot.")
        await update.message.reply_text(
            f"✅ *DuyWin*: {success_message}",
            parse_mode="MarkdownV2"
        )
        logger.info(f"User @{username} (user_id: {user_id}, chat_id: {chat_id}) đã kích hoạt Model Basic thành công")

    except Exception as e:
        logger.error(f"Lỗi trong hàm modelbasic_command cho user @{username} (user_id: {user_id}): {str(e)}")
        await update.message.reply_text(
            f"❌ *DuyWin*: Đã xảy ra lỗi khi khởi động Model Basic\\. Vui lòng thử lại sau hoặc liên hệ hỗ trợ: {escape_markdown_safe(SUPPORT_LINK)}",
            parse_mode="MarkdownV2"
        )