"""A short name that lets people recognise their own devices. The full User-Agent is not stored."""
# The first match wins. Chrome names Safari, Edge and Opera name Chrome, iPhone names Mac.
BROWSERS = (("Edg", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"), ("YaBrowser", "Yandex"),
            ("FxiOS", "Firefox"), ("Firefox/", "Firefox"), ("CriOS", "Chrome"), ("Chrome/", "Chrome"),
            ("Safari/", "Safari"), ("Dart/", "Mobil uygulama"), ("okhttp", "Mobil uygulama"))
SYSTEMS = (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"),
           ("CrOS", "Chromebook"), ("Mac OS X", "Mac"), ("Linux", "Linux"))


def device_name(agent: str) -> str:
    parts = [next((name for key, name in known if key in agent), "") for known in (BROWSERS, SYSTEMS)]
    return " · ".join(filter(None, parts)) or "Bilinmeyen cihaz"
