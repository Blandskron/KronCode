import re

def redact_secrets(text: str) -> str:
    if not isinstance(text, str):
        try:
            text = str(text)
        except Exception:
            return text
            
    # Patrones comunes para secretos:
    # 1. AWS Access Key ID: AKIA[0-9A-Z]{16}
    text = re.sub(r'AKIA[0-9A-Z]{16}', '[REDACTED_AWS_KEY]', text)
    
    # 2. Bearer tokens o Authorization headers
    text = re.sub(r'(Bearer\s+)[A-Za-z0-9\-\._~\+\/]+', r'\1[REDACTED_TOKEN]', text)
    
    # 3. Github tokens: ghp_[0-9a-zA-Z]{36}
    text = re.sub(r'gh[pousr]_[0-9a-zA-Z]{36}', '[REDACTED_GITHUB_TOKEN]', text)
    
    # 4. Asignaciones de password o secretos genéricos
    text = re.sub(r'(?i)(password|secret|api_key|apikey|token)[\s]*[:=][\s]*["\'][^"\']+["\']', r'\1=[REDACTED]', text)
    
    return text
