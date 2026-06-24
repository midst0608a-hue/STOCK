import os
import urllib.parse
from datetime import datetime

class ObsidianConnector:
    """
    Obsidian (黑曜石) 知識庫深度協作與連動模組
    """
    
    @staticmethod
    def extract_vault_name(vault_path: str) -> str:
        """
        從絕對路徑中提取 Vault 名稱
        """
        normalized = os.path.normpath(vault_path)
        return os.path.basename(normalized)

    @staticmethod
    def generate_yaml_frontmatter(title: str, tags: list, extra_meta: dict = None) -> str:
        """
        生成 Obsidian 格式的 YAML Frontmatter
        """
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        frontmatter = "---\n"
        frontmatter += f"title: \"{title}\"\n"
        frontmatter += f"date: {now_str}\n"
        
        # 預設標籤與自訂標籤合併
        all_tags = list(set(["quant-helper"] + (tags or [])))
        frontmatter += "tags:\n"
        for t in all_tags:
            # 確保 tag 沒有 # 符號，並以 Obsidian 支援的格式呈現
            t_clean = t.replace("#", "").strip()
            if t_clean:
                frontmatter += f"  - {t_clean}\n"
                
        if extra_meta:
            for k, v in extra_meta.items():
                if isinstance(v, list):
                    frontmatter += f"{k}:\n"
                    for item in v:
                        frontmatter += f"  - {item}\n"
                else:
                    frontmatter += f"{k}: \"{v}\"\n"
                    
        frontmatter += "---\n\n"
        return frontmatter

    @staticmethod
    def save_note_locally(vault_path: str, filename: str, content: str, folder_name: str = "Quant_Helper") -> tuple:
        """
        直寫本機檔案系統，將 Markdown 筆記存入 Obsidian Vault 的特定資料夾中。
        回傳: (success, message, absolute_path)
        """
        if not vault_path:
            return False, "未設定 Obsidian Vault 絕對路徑", ""
            
        try:
            vault_path = os.path.normpath(vault_path)
            target_dir = os.path.join(vault_path, folder_name)
            os.makedirs(target_dir, exist_ok=True)
            
            # 確保檔名安全，並加上 .md 尾綴
            safe_filename = filename.replace("/", "_").replace("\\", "_").replace(":", "_").strip()
            if not safe_filename.endswith(".md"):
                safe_filename += ".md"
                
            file_path = os.path.join(target_dir, safe_filename)
            
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(content)
                
            return True, f"成功寫入筆記：{os.path.join(folder_name, safe_filename)}", file_path
        except Exception as e:
            return False, f"寫入筆記失敗: {str(e)}", ""

    @staticmethod
    def generate_obsidian_uri(vault_path: str, filename: str, folder_name: str = "Quant_Helper", action: str = "open") -> str:
        """
        生成 Obsidian 協定連結。
        - open: 開啟現有筆記 (推薦，因為我們已經透過直寫寫入本機)
        """
        if not vault_path:
            return ""
            
        vault_name = ObsidianConnector.extract_vault_name(vault_path)
        
        safe_filename = filename.replace("/", "_").replace("\\", "_").replace(":", "_").strip()
        if not safe_filename.endswith(".md"):
            safe_filename += ".md"
            
        # Obsidian URI 路徑格式： Quant_Helper/MyNote.md
        note_relative_path = f"{folder_name}/{safe_filename}"
        
        params = {
            "vault": vault_name,
            "file": note_relative_path
        }
        
        encoded_params = urllib.parse.urlencode(params)
        return f"obsidian://{action}?{encoded_params}"
