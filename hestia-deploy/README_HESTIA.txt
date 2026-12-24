BidAnalyzer Pro - HestiaCP Deployment (docanalyzer.bidalert.in)
================================================================

1. In HestiaCP -> WEB -> docanalyzer.bidalert.in -> File Manager (public_html):
   - Remove the default placeholder index.html / robots.txt (optional)
   - Upload docanalyzer-deploy.zip and click "Unzip" in File Manager.

2. Add your API key in public_html/.env (via Hestia File Manager -> + New -> File named ".env"):
   GEMINI_API_KEY=your_gemini_api_key_here
   PORT=8010

3. SSH into your server (110.172.148.20) as root/sudo and run ONE command:
   sudo bash /home/bidalert/web/docanalyzer.bidalert.in/public_html/hestia-deploy/install.sh

4. Verify:
   https://docanalyzer.bidalert.in/health
   https://docanalyzer.bidalert.in/

