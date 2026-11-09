"""Persistent read-only reminder workflow. Explicit model-confirmed use/completion.

Own schema, not a Codex protocol. No transcript scanning or installation executor.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import time
import uuid
import check_updates as checker

OFF_TEXT = "关闭后，不再自动检查或提醒此 Skill 的更新。你仍可随时主动检查，也可重新开启。"
CHOICES = {"A": "更新指引（默认；不改本地文件）", "B": "申请代为更新（本版未实现执行器，不会据此覆盖文件）",
           "later": "本次暂不更新（累计5次后停止当前更新提醒；默认至少24小时且再次使用后才提醒）",
           "skip": "暂不更新／跳过此版本（停止当前更新提醒，下一版本或内容变化再提醒）",
           "off": "关闭此 Skill 自动检查和提醒（仍可主动检查或重新开启）"}
DEFAULTS = {"automatic": True, "check_seconds": 86400, "remind_seconds": 86400}
PUBLIC_SCOPE = "public-only-v1"


class Refused(ValueError):
    pass


def skill_id(value):
    if not isinstance(value, str) or not checker.re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", value):
        raise Refused("Skill ID 仅允许小写字母、数字、连字符，最多64字符")
    return value


def content_hash(files):
    return hashlib.sha256(json.dumps({k: hashlib.sha256(v).hexdigest() for k, v in files.items()}, sort_keys=True).encode()).hexdigest()


def fetch(config):
    args = ["--public-only", "--source-confirmed"]
    if config["kind"] == "github":
        args += ["--repo", config["repo"], "--subdir", config["subdir"], "--ref", config.get("ref", "HEAD")]
        if config.get("baseline"):
            args += ["--baseline", config["baseline"]]
    else:
        args += ["--skillhub-slug", config["slug"]]
        if config.get("baseline"):
            args += ["--baseline-version", config["baseline"]]
    args += ["--baseline-kind", config.get("baseline_kind", "observed")]
    return checker.check(checker.parser().parse_args(args))


class Store:
    def __init__(self, path, *, timeout=2):
        path = Path(path).resolve()
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=timeout, isolation_level=None)
        self.db.execute("PRAGMA trusted_schema=OFF")
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS preferences(scope TEXT,key TEXT,value TEXT,PRIMARY KEY(scope,key));
        CREATE TABLE IF NOT EXISTS skills(id TEXT PRIMARY KEY,config TEXT,registered REAL);
        CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,session TEXT,completed REAL);
        CREATE UNIQUE INDEX IF NOT EXISTS active_session ON tasks(session) WHERE completed IS NULL;
        CREATE TABLE IF NOT EXISTS uses(task TEXT,skill TEXT,used REAL,PRIMARY KEY(task,skill));
        CREATE TABLE IF NOT EXISTS checks(skill TEXT PRIMARY KEY,checked REAL,local_hash TEXT,payload TEXT);
        CREATE TABLE IF NOT EXISTS check_jobs(skill TEXT PRIMARY KEY,token TEXT,started REAL);
        CREATE TABLE IF NOT EXISTS pending(skill TEXT PRIMARY KEY,target TEXT,payload TEXT);
        CREATE TABLE IF NOT EXISTS reminders(skill TEXT,target TEXT,declines INTEGER DEFAULT 0,skipped INTEGER DEFAULT 0,last_shown REAL,PRIMARY KEY(skill,target));
        CREATE TABLE IF NOT EXISTS offers(id TEXT PRIMARY KEY,task TEXT,skill TEXT,target TEXT,created REAL,answer TEXT,delivered INTEGER DEFAULT 0,UNIQUE(task,skill,target));
        ''')

    def close(self):
        self.db.close()

    def pref(self, scope, key):
        if key not in DEFAULTS:
            raise Refused("未知偏好")
        for owner in (scope, "*"):
            row = self.db.execute("SELECT value FROM preferences WHERE scope=? AND key=?", (owner, key)).fetchone()
            if row:
                return json.loads(row[0])
        return DEFAULTS[key]

    def set_pref(self, scope, key, value):
        self.pref(scope, key)
        if value is not None and ((key == "automatic" and type(value) is not bool) or
                                  (key != "automatic" and (type(value) is not int or not 1 <= value <= 31536000))):
            raise Refused("automatic 必须为布尔值；周期为1至31536000秒")
        if value is None:
            self.db.execute("DELETE FROM preferences WHERE scope=? AND key=?", (scope, key))
        else:
            self.db.execute("INSERT OR REPLACE INTO preferences VALUES(?,?,?)", (scope, key, json.dumps(value)))
        return {"message": OFF_TEXT if key == "automatic" and value is False else "偏好已保存", "effective": {k: self.pref(scope, k) for k in DEFAULTS}}

    def register(self, config, now):
        allowed = {"id", "path", "kind", "repo", "subdir", "ref", "slug", "baseline", "baseline_kind", "source_confirmed"}
        if not isinstance(config, dict) or set(config) - allowed or config.get("source_confirmed") is not True:
            raise Refused("登记需要已确认的来源配置，不得按同名自动推断")
        sid = config.get("id")
        skill_id(sid)
        config = dict(config)
        # Legacy paths remain metadata, never a persistent local-read grant.
        if config.get("path"):
            if not isinstance(config["path"], str) or not Path(config["path"]).is_absolute():
                raise Refused("如提供历史安装位置，必须是明确的绝对路径")
            if self.path.is_relative_to(Path(config["path"])):
                raise Refused("状态库必须放在被检查 Skill 目录外")
        if config["kind"] == "github":
            checker.github_url(config["repo"])
            checker.skill_subdir(config["subdir"])
            checker.source_ref(config.get("ref", "HEAD"))
            if config.get("baseline") and not checker.re.fullmatch(r"[a-fA-F0-9]{40}", config["baseline"]):
                raise Refused("GitHub 基线必须是完整提交 SHA")
        elif config["kind"] == "skillhub":
            import skillhub_source as hub
            hub.identifier(config["slug"], "slug")
            if config.get("baseline"):
                hub.identifier(config["baseline"], "版本")
        else:
            raise Refused("不支持该来源")
        if config.get("baseline_kind", "observed") not in ("observed", "installed"):
            raise Refused("基线类型无效")
        # Never silently rebind a tracked skill or reset its choices.
        if self.db.execute("SELECT 1 FROM skills WHERE id=?", (sid,)).fetchone():
            raise Refused("该 Skill 已登记；不得覆盖原来源及提醒状态")
        self.db.execute("INSERT INTO skills VALUES(?,?,?)", (sid, json.dumps(config, ensure_ascii=False), now))
        return {"registered": sid, "baseline_kind": config.get("baseline_kind", "observed")}

    def start(self, session):
        if not checker.re.fullmatch(r"[a-f0-9]{64}", session):
            raise Refused("需要接入层提供的会话摘要，不接受原始会话标识")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            existing = self.db.execute("SELECT id FROM tasks WHERE session=? AND completed IS NULL", (session,)).fetchone()
            if existing:
                return existing[0]
            task = uuid.uuid4().hex
            self.db.execute("INSERT INTO tasks VALUES(?,?,NULL)", (task, session))
            return task
        finally:
            self.db.commit()

    def active(self, task):
        row = self.db.execute("SELECT * FROM tasks WHERE id=?", (task,)).fetchone()
        if not row or row["completed"] is not None:
            raise Refused("任务不存在或已完成")
        return row

    def cancel(self, task):
        self.active(task)
        self.db.execute("UPDATE tasks SET completed=-1 WHERE id=?", (task,))
        return {"cancelled":True,"message":"任务取消，不生成完成提醒"}

    def used(self, task, skill, now, *, actual_use=False, named_by_user=False, fetcher=fetch):
        self.active(task)
        if not actual_use:
            raise Refused("只有实际应用 Skill 才可登记；阅读或审查不算使用")
        if not named_by_user:
            raise Refused("用时检查仅针对用户点名或明确要求使用的 Skill")
        if not self.db.execute("SELECT 1 FROM skills WHERE id=?", (skill,)).fetchone():
            return {"status": "source_unknown", "message": "未登记的 Skill，不联网、不虚构统计"}
        self.db.execute("INSERT OR IGNORE INTO uses VALUES(?,?,?)", (task, skill, now))
        return self.check(skill, now, fetcher=fetcher)

    def check(self, skill, now, *, manual=False, fetcher=fetch):
        row = self.db.execute("SELECT config FROM skills WHERE id=?", (skill,)).fetchone()
        if not row:
            return {"status": "source_unknown"}
        if not manual and not self.pref(skill, "automatic"):
            return {"status": "manual_only", "message": OFF_TEXT}
        # Claim briefly; network runs without a database write lock. Expired crashed
        # jobs may be replaced; their late results cannot overwrite the new claimant.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            config = json.loads(self.db.execute("SELECT config FROM skills WHERE id=?", (skill,)).fetchone()[0])
            digest = PUBLIC_SCOPE
            job = self.db.execute("SELECT * FROM check_jobs WHERE skill=?", (skill,)).fetchone()
            if job and 0 <= now-job["started"] < 600:
                return {"status":"check_in_progress", "message":"该Skill正在检查；本次不使用未完成检查发出提醒"}
            cached = self.db.execute("SELECT * FROM checks WHERE skill=?", (skill,)).fetchone()
            if not manual and cached and cached["local_hash"] == digest and 0 <= now - cached["checked"] < self.pref(skill, "check_seconds"):
                return {**json.loads(cached["payload"]), "cached": True}
            token=uuid.uuid4().hex
            self.db.execute("INSERT OR REPLACE INTO check_jobs VALUES(?,?,?)",(skill,token,now))
        finally:
            self.db.commit()
        try:
            report = fetcher(config)
            if report.get("status") not in {"upstream_unchanged", "baseline_unknown", "history_diverged", "upstream_changed"}:
                raise Refused("未获得可信来源判定")
            if report.get("local_compared") is not False or report.get("mode") != "public_only":
                raise Refused("提醒只接受公开来源检查；本机比较应单独执行")
            if any(report.get(k) is not None for k in ("local_vs_target", "local_changes_from_baseline", "local_declared_version")):
                raise Refused("公开来源结果不得包含本机比较结论")
            target = report.get("target_content_id")
            if not isinstance(target, str) or not checker.re.fullmatch(r"[a-f0-9]{64}", target):
                raise Refused("缺少固定内容摘要")
        except (checker.CheckError, OSError, ValueError):
            report = {"status": "check_failed", "message": "检查未完成；不是没有更新，下次周期或主动检查可重试"}
        self.db.execute("BEGIN IMMEDIATE")
        try:
            job=self.db.execute("SELECT token FROM check_jobs WHERE skill=?",(skill,)).fetchone()
            if not job or job[0]!=token:
                return {"status":"check_superseded","message":"已有新的检查取代本次，丢弃旧结果"}
            self.db.execute("DELETE FROM check_jobs WHERE skill=?",(skill,))
            if not manual and not self.pref(skill,"automatic"):
                return {"status":"manual_only","message":OFF_TEXT}
            self.db.execute("INSERT OR REPLACE INTO checks VALUES(?,?,?,?)", (skill, now, digest, json.dumps(report, ensure_ascii=False)))
            if report["status"] == "upstream_changed":
                self.db.execute("INSERT OR REPLACE INTO pending VALUES(?,?,?)", (skill, report["target_content_id"], json.dumps(report, ensure_ascii=False)))
            elif report["status"] in ("history_diverged", "baseline_unknown"):
                self.db.execute("DELETE FROM pending WHERE skill=?", (skill,))
            elif report["status"] == "upstream_unchanged":
                self.db.execute("DELETE FROM pending WHERE skill=? AND target!=?", (skill, report["target_content_id"]))
                pending = self.db.execute("SELECT payload FROM pending WHERE skill=?", (skill,)).fetchone()
                if pending:
                    # Keep the original upstream-change baseline/evidence, refresh only
                    # the local comparison and current target metadata from this check.
                    updated = json.loads(pending[0])
                    for key in ("target_version", "target_version_status",
                                "target_commit", "checked_at_utc", "warnings", "comparison_method", "advice", "versions_behind"):
                        if key in report:
                            updated[key] = report[key]
                    updated.update(mode="public_only", local_compared=False,
                                   local_declared_version=None, local_vs_target=None,
                                   local_changes_from_baseline=None)
                    updated.pop("ignored_local_directories", None)
                    updated.pop("latest_local_check_status", None)
                    updated["latest_public_check_status"] = report["status"]
                    self.db.execute("UPDATE pending SET payload=? WHERE skill=?", (json.dumps(updated, ensure_ascii=False), skill))
            # Preserve pending notification across subsequent unchanged observations.
            # Do not advance an evidenced installed baseline, only observation baselines.
            if report["status"] in ("baseline_unknown", "upstream_changed", "upstream_unchanged") and config.get("baseline_kind", "observed") == "observed":
                baseline = report.get("target_commit") if config["kind"] == "github" else report.get("target_version")
                if baseline:
                    config["baseline"] = baseline
                    self.db.execute("UPDATE skills SET config=? WHERE id=?", (json.dumps(config, ensure_ascii=False), skill))
            return report
        finally:
            self.db.commit()

    def finish(self, task, now, *, completed=False):
        if not completed:
            raise Refused("回合结束不等于任务完成；等待回答、审批或工作未完不能 finish")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.active(task)
            self.db.execute("UPDATE tasks SET completed=? WHERE id=?", (now, task))
            offers = []
            for use in self.db.execute("SELECT skill,used FROM uses WHERE task=?", (task,)).fetchall():
                skill = use["skill"]
                pending = self.db.execute("SELECT * FROM pending WHERE skill=?", (skill,)).fetchone()
                cached = self.db.execute("SELECT * FROM checks WHERE skill=?", (skill,)).fetchone()
                if not pending or not cached or not self.pref(skill, "automatic") or self.db.execute("SELECT 1 FROM check_jobs WHERE skill=?",(skill,)).fetchone():
                    continue
                if json.loads(cached["payload"])["status"] == "check_failed" or not 0 <= now - cached["checked"] < self.pref(skill, "check_seconds"):
                    continue
                if cached["local_hash"] != PUBLIC_SCOPE:
                    continue
                target = pending["target"]
                self.db.execute("INSERT OR IGNORE INTO reminders(skill,target) VALUES(?,?)", (skill, target))
                reminder = self.db.execute("SELECT * FROM reminders WHERE skill=? AND target=?", (skill, target)).fetchone()
                last = reminder["last_shown"]
                if reminder["skipped"] or reminder["declines"] >= 5 or (last is not None and (now - last < self.pref(skill, "remind_seconds") or use["used"] <= last)):
                    continue
                oid = uuid.uuid4().hex
                self.db.execute("INSERT INTO offers VALUES(?,?,?,?,?,NULL,0)", (oid, task, skill, target, now))
                self.db.execute("UPDATE reminders SET last_shown=? WHERE skill=? AND target=?", (now, skill, target))
                offers.append({"offer": oid, "skill": skill, "report": json.loads(pending["payload"]), "choices": CHOICES, "default": "A", "postponed": reminder["declines"]})
            return offers
        except Exception:
            self.db.rollback()
            raise
        finally:
            if self.db.in_transaction:
                self.db.commit()

    def respond(self, offer, answer, now):
        if answer == "no_response":
            return {"message": "未回应，不计拒绝"}
        if answer not in CHOICES:
            raise Refused("未知选项")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute("SELECT * FROM offers WHERE id=?", (offer,)).fetchone()
            if not row or row["answer"]:
                raise Refused("提醒不存在或已回答")
            pending = self.db.execute("SELECT target FROM pending WHERE skill=?", (row["skill"],)).fetchone()
            if not pending or pending[0] != row["target"]:
                raise Refused("目标已变化；请主动重新检查，不能将旧选择套用到新版本")
            # A first manual offer has no automatic reminder row yet. Ensure
            # its explicit choice persists, also for offers created before this fix.
            self.db.execute("INSERT OR IGNORE INTO reminders(skill,target) VALUES(?,?)", (row["skill"], row["target"]))
            self.db.execute("UPDATE offers SET answer=?,delivered=1 WHERE id=?", (answer, offer))
            self.db.execute("UPDATE reminders SET declines=declines+?,skipped=MAX(skipped,?),last_shown=? WHERE skill=? AND target=?",
                            (int(answer == "later"), int(answer == "skip"), now, row["skill"], row["target"]))
            if answer == "off":
                self.db.execute("INSERT OR REPLACE INTO preferences VALUES(?,?,?)", (row["skill"], "automatic", "false"))
            message = OFF_TEXT if answer == "off" else ("本版没有代为更新执行器；保留本地文件，提供A指引，不沿用本次B选择授权" if answer == "B" else "选择已保存")
            return {"message": message, "updates_performed": False}
        except Exception:
            self.db.rollback()
            raise
        finally:
            if self.db.in_transaction:
                self.db.commit()

    def manual_offer(self, skill, now):
        # Caller must first perform a fresh manual check, even when automatic is off.
        cached = self.db.execute("SELECT * FROM checks WHERE skill=?", (skill,)).fetchone()
        pending = self.db.execute("SELECT * FROM pending WHERE skill=?", (skill,)).fetchone()
        if not cached or not pending or cached["checked"] != now or json.loads(cached["payload"])["status"] == "check_failed":
            return None
        task, oid = uuid.uuid4().hex, uuid.uuid4().hex
        self.db.execute("INSERT INTO offers VALUES(?,?,?,?,?,NULL,0)", (oid, task, skill, pending["target"], now))
        return {"offer": oid, "skill": skill, "report": json.loads(pending["payload"]), "choices": CHOICES, "default":"A", "manual":True}

    def delivered(self, offer):
        self.db.execute("UPDATE offers SET delivered=1 WHERE id=?", (offer,))

    def status(self, now):
        rows = []
        for item in self.db.execute("SELECT * FROM skills ORDER BY id"):
            skill = item["id"]
            usage = self.db.execute("SELECT COUNT(*) FROM uses WHERE skill=? AND used>=? AND used<=?", (skill, now-30*86400, now)).fetchone()
            last_used = self.db.execute("SELECT MAX(used) FROM uses WHERE skill=? AND used<=?", (skill,now)).fetchone()[0]
            check = self.db.execute("SELECT checked,payload,local_hash FROM checks WHERE skill=?", (skill,)).fetchone()
            result = json.loads(check["payload"]) if check else None
            if result is not None and check["local_hash"] != PUBLIC_SCOPE:
                result = {"status": "legacy_result_requires_refresh", "historic_result": result,
                          "message": "旧版历史结果，不代表当前公开检查或当前本机状态；需要重新检查"}
            rows.append({"skill": skill, "observed_tasks_30d": usage[0], "classification": "暂无法判断：模型登记不保证完整覆盖", "last_observed": last_used,
                         "tracking_since": item["registered"], "preferences": {k:self.pref(skill,k) for k in DEFAULTS},
                         "last_check": check["checked"] if check else None, "result": result})
        return rows


def main():
    p = argparse.ArgumentParser(description="Codex 协作式自动检查与任务结束提醒；不执行更新", allow_abbrev=False)
    p.add_argument("--db", required=True, help="安装目录外的状态数据库")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("register"); r.add_argument("config", help="已核实来源的 JSON 文件")
    r = sub.add_parser("start"); r.add_argument("--session", required=True)
    r = sub.add_parser("used"); r.add_argument("--task", required=True); r.add_argument("--skill", required=True); r.add_argument("--actual-use", action="store_true", required=True); r.add_argument("--named-by-user", action="store_true", required=True)
    r = sub.add_parser("finish"); r.add_argument("--task", required=True); r.add_argument("--completed", action="store_true", required=True)
    r = sub.add_parser("cancel"); r.add_argument("--task", required=True)
    r = sub.add_parser("respond"); r.add_argument("--offer", required=True); r.add_argument("--answer", choices=[*CHOICES,"no_response"], required=True)
    r = sub.add_parser("preferences"); r.add_argument("--skill", default="*"); r.add_argument("--key", choices=DEFAULTS, required=True); r.add_argument("--value", required=True, help="JSON true/false，秒数或null恢复继承")
    r = sub.add_parser("check"); r.add_argument("--skill", required=True)
    r = sub.add_parser("delivered"); r.add_argument("--offer", required=True)
    sub.add_parser("status")
    a = p.parse_args()
    store = Store(a.db)
    try:
        now = time.time()
        if a.cmd == "register": result = store.register(json.loads(Path(a.config).read_text(encoding="utf-8-sig")), now)
        elif a.cmd == "start": result = {"task":store.start(a.session)}
        elif a.cmd == "used": result = store.used(a.task,a.skill,now,actual_use=a.actual_use,named_by_user=a.named_by_user)
        elif a.cmd == "finish": result = {"offers":store.finish(a.task,now,completed=a.completed)}
        elif a.cmd == "cancel": result = store.cancel(a.task)
        elif a.cmd == "respond": result = store.respond(a.offer,a.answer,now)
        elif a.cmd == "preferences": result = store.set_pref(a.skill,a.key,json.loads(a.value))
        elif a.cmd == "check": result = {"report":store.check(a.skill,now,manual=True), "offer":store.manual_offer(a.skill,now)}
        elif a.cmd == "delivered": store.delivered(a.offer); result = {"delivery_recorded":True}
        else: result = store.status(now)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0
    except (ValueError, OSError, sqlite3.Error, checker.CheckError, KeyError):
        print(json.dumps({"status":"operation_failed","message":"参数、来源或本地状态无法核验；未执行更新，请检查配置后重试"},ensure_ascii=False))
        return 2
    finally:
        store.close()


if __name__ == "__main__":
    if hasattr(sys.stdout,"reconfigure"): sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
