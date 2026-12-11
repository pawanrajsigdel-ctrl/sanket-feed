"""One-off probe (step 3): the ajax block of ShareSansar's floorsheet table and its company list."""
import re, requests
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0 (Sanket data check)"
t = S.get("https://www.sharesansar.com/floorsheet", timeout=40).text
i = t.find('"ajax": {'); print("AJAX", t[i:i+900].replace("\n", " | "))
j = t.find('id="company"'); print("COMPANY", t[j-60:j+420].replace("\n", " | ") if j > 0 else "none")
k = t.find('name="date"'); print("DATE", t[k-120:k+200].replace("\n", " | ") if k > 0 else "none")
print("OPTS", re.findall(r'<option[^>]*value="(\d+)"[^>]*>([^<]{2,60})<', t)[:6], len(re.findall(r"<option", t)))
