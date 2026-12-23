"""Local Coze Studio development API. Never persist login cookies or user credentials."""

import getpass
import json
import os
import sys
import uuid

import requests


class Studio:
    def __init__(self, space, project):
        self.scope = dict(space_id=space, project_id=project)
        self.session = requests.Session()
        self.session.trust_env = False
        self.base = "http://127.0.0.1:8888/api/"
        email = os.environ.get("COZE_EMAIL") or input("Coze email: ")
        password = getpass.getpass("Coze password: ") if sys.stdin.isatty() else input()
        r = self.session.post(
            self.base + "passport/web/email/login/",
            json=dict(email=email, password=password),
            timeout=(5, 75),
        )
        if not r.ok or not r.headers.get("Set-Cookie"):
            raise RuntimeError("Local Coze login failed")
        self.session.headers["Cookie"] = r.headers["Set-Cookie"].split(";")[0]

    def call(self, endpoint, **payload):
        url = self.base + "workflow_api/" + endpoint
        if endpoint == "get_process":
            r = self.session.get(url, params=payload, timeout=(5, 60))
        else:
            r = self.session.post(url, json=payload, timeout=(5, 115))
        r.raise_for_status()
        d = r.json()
        if d.get("code"):
            raise RuntimeError((d.get("msg") or d.get("message") or str(d["code"]))[:500])
        return d.get("data", d)

    def detail(self, wf):
        return self.call(
            "workflow_detail_info",
            space_id=self.scope["space_id"],
            workflow_filter_list=[{"workflow_id": wf}],
        )

    def create(self, name, desc, icon):
        return self.call("create", **self.scope, name=name, desc=desc, icon_uri=icon)["workflow_id"]

    def save(self, wf, graph):
        return self.call(
            "save",
            space_id=self.scope["space_id"],
            workflow_id=wf,
            schema=json.dumps(graph, ensure_ascii=False),
            submit_commit_id=uuid.uuid4().hex,
        )

    def run(self, wf, inputs):
        return self.call("test_run", **self.scope, workflow_id=wf, input=inputs)["execute_id"]

    def process(self, wf, execution):
        return self.call(
            "get_process", space_id=self.scope["space_id"], workflow_id=wf, execute_id=execution
        )
