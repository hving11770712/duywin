import os
import pandas as pd
import asyncio
import json
import tempfile
import shutil
from telegram.error import Forbidden, RetryAfter
from model.modelfree import phanTich
from lenh.config import (
    ADMIN_IDS, ACCOUNT_FILE, running_tasks, model_users, model_predictions,
    last_processed_phien, db, logger, SUPPORT_LINK, escape_markdown_safe
)
from datetime import datetime

# ====== Hàm lưu/đọc phiên gần nhất đã gửi (an toàn tuyệt đối) ======

def save_last_sent_result(phien, data, filename="last_sent_result.json"):
    """
    Lưu phiên và dữ liệu liên quan ra file JSON (an toàn, không bao giờ ghi rỗng hoặc lỗi).
    """
    if not data or not phien:
        logger.warning(f"SKIP SAVE: Không có data hoặc phien, tránh ghi rỗng file! Data: {data}, Phien: {phien}")
        return
    try:
        to_save = {"phien": phien, "data": data}
        # Ghi ra file tạm rồi move sang file thật (atomic write)
        with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8") as tf:
            json.dump(to_save, tf, ensure_ascii=False)
            tempname = tf.name
        shutil.move(tempname, filename)
        logger.info(f"Đã lưu phiên {phien} vào {filename}: {data}")
    except Exception as e:
        logger.error(f"Lỗi lưu file last_sent_result: {e}")

def load_last_sent_result(filename="last_sent_result.json"):
    """
    Đọc dữ liệu phiên đã gửi gần nhất từ file.
    Trả về dict data chuẩn cho API, hoặc None nếu lỗi.
    """
    if os.path.exists(filename):
        try:
            with open(filename, "r", encoding="utf-8") as f:
                data = json.load(f)
                phien = data.get("phien")
                raw = data.get("data", {})
                dice_str = raw.get("dice", "0-0-0")
                try:
                    xucxac = [int(x) for x in dice_str.split('-')]
                except Exception:
                    xucxac = [0,0,0]
                return {
                    "phien": phien,
                    "xucxac": xucxac,
                    "tong": raw.get("total", 0),
                    "ketqua": raw.get("result", ""),
                    "prediction": raw.get("predict_next", ""),
                }
        except Exception as e:
            logger.warning(f"Lỗi đọc JSON từ {filename}: {e}")
            return None
    return None

# ====== Hàm monitor chính ======

async def monitor_csv_and_notify(bot, model):
    global last_processed_phien, model_predictions
    logger.info(f"Bắt đầu giám sát CSV cho model {model}")
    while model in running_tasks:
        try:
            logger.debug(f"Kiểm tra file CSV cho model {model}")
            if not os.path.exists("taixiu_results.csv"):
                logger.warning(f"File taixiu_results.csv không tồn tại cho model {model}")
                for admin_id in ADMIN_IDS:
                    await bot.send_message(
                        chat_id=admin_id,
                        text=f"⚠️ *DuyWin*: File taixiu_results.csv không tồn tại cho model {escape_markdown_safe(model)}\\!",
                        parse_mode="MarkdownV2"
                    )
                await asyncio.sleep(5)
                continue

            df = pd.read_csv("taixiu_results.csv")
            if df.empty:
                logger.warning(f"File taixiu_results.csv rỗng cho model {model}")
                for admin_id in ADMIN_IDS:
                    await bot.send_message(
                        chat_id=admin_id,
                        text=f"⚠️ *DuyWin*: File taixiu_results.csv rỗng cho model {escape_markdown_safe(model)}\\!",
                        parse_mode="MarkdownV2"
                    )
                await asyncio.sleep(5)
                continue

            latest_row = df.iloc[-1]
            current_phien = latest_row['Phien']
            logger.debug(f"Phiên mới nhất: {current_phien}, last_processed_phien: {last_processed_phien}")

            if current_phien <= last_processed_phien:
                logger.debug(f"Không có phiên mới cho model {model}: current_phien={current_phien}, last_processed_phien={last_processed_phien}")
                await asyncio.sleep(1)
                continue

            # Xử lý kết quả thực tế
            dice1, dice2, dice3 = latest_row['Xuc_xac_1'], latest_row['Xuc_xac_2'], latest_row['Xuc_xac_3']
            total = latest_row['Tong']
            result_text = latest_row['Ket_qua'].replace('Tai', 'Tài').replace('Xiu', 'Xỉu')

            # Thoát ký tự cho MarkdownV2
            safe_phien = escape_markdown_safe(str(current_phien))
            safe_dice = escape_markdown_safe(f"{dice1}-{dice2}-{dice3}")
            safe_total = escape_markdown_safe(str(total))
            safe_result = escape_markdown_safe(result_text)

            message = (
                f"🎲 *DuyWin*: Phiên {safe_phien} kết quả thực tế:\n"
                f"Xúc xắc: {safe_dice}\n"
                f"Tổng: {safe_total} \\- Kết quả: {safe_result}"
            )

            # Xử lý dự đoán
            if model in ["basic", "vip"] and len(df) >= 4:
                if model_predictions[model]["maPhien"] != current_phien + 1:
                    recent_rolls = df[['Xuc_xac_1', 'Xuc_xac_2', 'Xuc_xac_3']].tail(1).values.tolist()[0]
                    try:
                        next_duDoan = phanTich(current_phien, recent_rolls[0], recent_rolls[1], recent_rolls[2])
                        if next_duDoan == 0:
                            model_predictions[model]["result"] = "Bỏ qua cầu này"
                        else:
                            model_predictions[model]["result"] = "Tài" if next_duDoan == 1 else "Xỉu"
                        model_predictions[model]["maPhien"] = current_phien + 1
                    except Exception as e:
                        logger.error(f"Lỗi khi gọi phanTich cho model {model}: {e}")
                        model_predictions[model]["result"] = "Lỗi dự đoán"
                        model_predictions[model]["maPhien"] = current_phien + 1

                safe_next_phien = escape_markdown_safe(str(current_phien + 1))
                safe_prediction = escape_markdown_safe(model_predictions[model]["result"])
                message += (
                    f"\n🎯 Dự đoán phiên {safe_next_phien}: {safe_prediction} "
                    f"\\(Model {escape_markdown_safe(model.capitalize())}\\)"
                )

            # Gửi tin nhắn
            tasks = []
            invalid_user_ids = set()
            blocked_user_ids = set()
            accounts = db.load_json(ACCOUNT_FILE)
            now = datetime.now()

            logger.info(f"model_users['{model}'] trước khi gửi: {model_users[model]}")
            for chat_id in model_users[model].copy():
                # Kiểm tra tài khoản
                user_info = next((info for u, info in accounts.items() if info.get("chat_id") == chat_id), None)
                if not user_info:
                    invalid_user_ids.add(chat_id)
                    logger.warning(f"Không tìm thấy tài khoản cho chat_id {chat_id} trong model {model}. Đã xóa khỏi model_users")
                    continue

                # Kiểm tra thời hạn
                expiry = user_info.get("model_expiry", {}).get(model)
                if expiry:
                    try:
                        if datetime.strptime(expiry, "%Y-%m-%d %H:%M:%S") < now:
                            invalid_user_ids.add(chat_id)
                            logger.info(f"Model {model} của chat_id {chat_id} đã hết hạn. Đã xóa khỏi model_users")
                            try:
                                await bot.send_message(
                                    chat_id=chat_id,
                                    text=f"❌ *DuyWin*: Model {escape_markdown_safe(model)} của bạn đã hết hạn\\. Mua lại bằng /buymodel {model}\\.",
                                    parse_mode="MarkdownV2"
                                )
                            except Exception as e:
                                logger.error(f"Lỗi khi gửi thông báo hết hạn cho chat_id {chat_id}: {e}")
                            continue
                    except ValueError:
                        logger.error(f"Thời hạn không hợp lệ cho model {model} của chat_id {chat_id}: {expiry}. Đã xóa khỏi model_users")
                        invalid_user_ids.add(chat_id)
                        continue

                tasks.append((
                    chat_id,
                    bot.send_message(chat_id=chat_id, text=message, parse_mode="MarkdownV2")
                ))

            if invalid_user_ids:
                model_users[model].difference_update(invalid_user_ids)
                logger.info(f"Đã loại bỏ {len(invalid_user_ids)} chat_id không hợp lệ hoặc hết hạn khỏi model_users['{model}']: {invalid_user_ids}")

            for chat_id, task in tasks:
                try:
                    await task
                    logger.info(f"Đã gửi dự đoán phiên {current_phien} đến chat_id {chat_id} (model: {model})")
                except Forbidden:
                    blocked_user_ids.add(chat_id)
                    username = next((u for u, v in accounts.items() if v.get("chat_id") == chat_id), f"ID_{chat_id}")
                    safe_username = escape_markdown_safe(username)
                    logger.warning(f"Người dùng @{safe_username} (chat_id: {chat_id}) đã chặn bot trong model {model}. Đã xóa khỏi model_users")
                    for admin_id in ADMIN_IDS:
                        try:
                            await bot.send_message(
                                chat_id=admin_id,
                                text=f"⚠️ *DuyWin*: Người dùng @{safe_username} \\(chat_id: {chat_id}\\) đã chặn bot trong model {model}",
                                parse_mode="MarkdownV2"
                            )
                        except Exception as e:
                            logger.error(f"Lỗi khi gửi thông báo chặn bot tới admin {admin_id}: {e}")
                except RetryAfter as e:
                    logger.warning(f"Vượt giới hạn Telegram cho chat_id {chat_id}, chờ {e.retry_after} giây")
                    await asyncio.sleep(e.retry_after)
                    try:
                        await bot.send_message(chat_id=chat_id, text=message, parse_mode="MarkdownV2")
                        logger.info(f"Đã gửi lại dự đoán phiên {current_phien} đến chat_id {chat_id} (model: {model})")
                    except Exception as e2:
                        logger.error(f"Lỗi khi gửi lại tin nhắn cho chat_id {chat_id}: {e2}")
                except Exception as e:
                    logger.error(f"Lỗi khi gửi tin nhắn đến chat_id {chat_id} (model: {model}): {e}")

            if blocked_user_ids:
                model_users[model].difference_update(blocked_user_ids)
                logger.info(f"Đã loại bỏ {len(blocked_user_ids)} người dùng chặn bot khỏi model_users['{model}']: {blocked_user_ids}")

            # ==== Lưu lại phiên vừa gửi lên Telegram (chỉ khi gửi xong ít nhất 1 người) ====
            if tasks:
                result_data = {
                    "dice": f"{int(dice1)}-{int(dice2)}-{int(dice3)}",
                    "total": int(total),
                    "result": str(result_text),
                    "model": str(model),
                    "send_time": str(datetime.now()),
                    "predict_next": str(model_predictions[model].get("result")),
                }
                save_last_sent_result(int(current_phien), result_data)


            last_processed_phien = current_phien
            logger.debug(f"Cập nhật last_processed_phien={last_processed_phien} cho model {model}")

            await asyncio.sleep(1)
        except Exception as e:
            logger.error(f"Lỗi khi đọc CSV hoặc xử lý model {model}: {e}")
            await asyncio.sleep(5)
