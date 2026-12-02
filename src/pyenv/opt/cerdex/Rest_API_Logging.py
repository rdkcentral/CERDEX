##########################################################################
# If not stated otherwise in this file or this component's LICENSE
# file the following copyright and licenses apply:
#
# Copyright 2026 RDK Management
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
##########################################################################

from flask import Flask, request, send_from_directory
import os
import re

app = Flask(__name__)

# Lightning apps served at /rdk-test-tool/fileStore/lightning-apps/<path>
# Set lightning_apps_loc = "http://<TM_IP>:8080/rdk-test-tool/fileStore/lightning-apps/" in MediaValidationVariables.py
LIGHTNING_BUILD = "/opt/tdkv_repo/framework/fileStore/lightning-apps"

# Test streams served at /streams/<path>
# Set test_streams_base_path = "http://<TM_IP>:8080/streams/" in MediaValidationVariables.py
# Place extracted stream zip contents under this directory
TEST_STREAMS_PATH = "/opt/tdkv_repo/streams"

LOG_BASE_PATH = "/opt/tdkv_repo/Logs/"

_ID_RE = re.compile(r'^\d+$')

@app.route("/")
def index():
    return "TDK Media Server", 200

@app.route("/rdk-test-tool/fileStore/lightning-apps/<path:path>")
def lightning_app_files(path):
    return send_from_directory(LIGHTNING_BUILD, path)

@app.route("/streams/<path:path>")
def stream_files(path):
    return send_from_directory(TEST_STREAMS_PATH, path)

@app.route("/execution/createFileAndWrite")
def create_file_and_write():
    exec_id = request.args.get("execId", "")
    exec_dev_id = request.args.get("execDevId", "")
    result_id = request.args.get("resultId", "")
    log_text = request.args.get("test", "")

    if not (_ID_RE.match(exec_id) and _ID_RE.match(exec_dev_id) and _ID_RE.match(result_id)):
        return "Bad Request", 400

    exec_dir = os.path.join(LOG_BASE_PATH, exec_id)
    os.makedirs(exec_dir, exist_ok=True)

    file_path = os.path.join(
        exec_dir,
        f"{exec_id}_{exec_dev_id}_{result_id}_mvs_applog.txt"
    )

    with open(file_path, "a") as f:
        f.write(log_text + "\n")

    return "OK", 200

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, use_reloader=False)
