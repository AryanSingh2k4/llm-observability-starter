"""Generate the compact, Relay-only MCP dashboard."""
import json
from pathlib import Path

PROM = {"type":"prometheus","uid":"prometheus"}
LOKI = {"type":"loki","uid":"loki"}
SCOPE = 'service_name="ops-assistant"'


def build_mcp():
    panels = []

    def add(title, kind, position, series, options, defaults, note, datasource=PROM):
        x,y,w,h = position
        targets=[]
        for index,(label,expression) in enumerate(series.items()):
            targets.append(dict(refId=chr(65+index), expr=expression, legendFormat=label,
                                datasource=datasource, instant=kind!="logs", range=kind=="logs",
                                **({"format":"table"} if kind=="table" else {})))
        panel=dict(id=len(panels)+1, title=title, type=kind, description=note, datasource=datasource,
                   gridPos=dict(x=x,y=y,w=w,h=h), targets=targets, options=options,
                   fieldConfig=dict(defaults=defaults,overrides=[]))
        panels.append(panel)
        return panel

    state = "relay_mcp_status{"+SCOPE+"}"
    available = "relay_mcp_enabled{"+SCOPE+"}"
    calls = "relay_mcp_calls_total{"+SCOPE+"}"
    for i,(title,expr,color,note) in enumerate([
        ("Servers", "count("+state+")","#77BFFF","All configured MCP servers, including those awaiting sign-in."),
        ("Connected", "sum("+state+" == bool 1)","#60DCC6","Successful tool discovery. Checked every minute."),
        ("Available tools","sum("+available+")","#BBA2FF","Distinct server and tool pairs enabled for Relay."),
        ("Prompt tool calls","sum(increase(relay_mcp_calls_total{"+SCOPE+',origin="prompt"}[$__range]))',
         "#FFB566","Calls from prompts in the selected period. Excludes direct buttons and connection tests.")]):
        add(title,"stat",(6*i,0,6,3),{"Value":expr},dict(graphMode="none",colorMode="value",textMode="value",
            reduceOptions=dict(calcs=["lastNotNull"],values=False)),dict(decimals=0,color=dict(mode="fixed",fixedColor=color)),note)

    table=add("Servers and tools","table",(0,3,13,6),
        {"Status":"max by(server) ("+state+")","Catalog":"max by(server) (relay_mcp_catalog{"+SCOPE+"})",
         "Available":"max by(server) ("+available+")"},
        dict(showHeader=True,cellHeight="sm"),dict(custom=dict(minWidth=90),decimals=0),
        "Catalog counts everything advertised. Available counts only tools Relay permits. A dash means the catalog could not be read.")
    table["transformations"]=[dict(id="joinByField",options=dict(byField="server",mode="outerTabular")),
        dict(id="organize",options=dict(excludeByName={"Time 1":True,"Time 2":True,"Time 3":True,"Time":True},
            renameByName={"server":"Server","Value #A":"Status","Value #B":"Catalog","Value #C":"Available"}))]
    def mapping(name,values):
        return dict(matcher=dict(id="byName",options=name),properties=[
            dict(id="mappings",value=[dict(type="value",options=values)]),
            dict(id="custom.cellOptions",value={"type":"color-text"})])
    table["fieldConfig"]["overrides"]=[
        mapping("Status",{"0":dict(text="Offline",color="red"),"1":dict(text="Connected",color="green"),
                          "2":dict(text="Sign in",color="orange")}),
        mapping("Catalog",{"-1":dict(text="—",color="gray")})]
    add("Calls by tool","bargauge",(13,3,11,6),
        {"{{server}} · {{tool}}":"sort_desc(sum by(server,tool) (increase("+calls+"[$__range]))) > 0"},
        dict(displayMode="basic",orientation="horizontal",showUnfilled=True,reduceOptions=dict(calcs=["lastNotNull"],values=False)),
        dict(min=0,decimals=0,color=dict(mode="fixed",fixedColor="#75C7FA"),noValue="No calls"),
        "Includes direct reads and prompts. Counts are Prometheus estimates over the selected period.")
    changes = ('{service_name="ops-assistant"} |= "decision" |= "${request}" | json '
               '| line_format "{{.change}} · {{.decision}} · {{.ms}} ms · {{.trace_id}}"')
    add("GitHub changes · automatic changes and checks","logs",(0,9,24,7),{"Changes":changes},
        dict(showTime=True,wrapLogMessage=True,enableLogDetails=True,sortOrder="Descending",showLabels=False),
        {}, "Verified means Relay read back the change. Failed means GitHub rejected it. Blocked means nothing was sent. If Relay could not verify, check GitHub before retrying.",LOKI)
    query = ('{service_name="ops-assistant"} |= "tool_path" |= "${request}" | json '
             '| line_format "{{if .summary}}{{.summary}}{{else}}{{.tool_path}}{{end}} · {{.trace_id}}"')
    add("What Relay did · in order","logs",(0,16,24,11),{"Requests":query},
        dict(showTime=True,wrapLogMessage=True,enableLogDetails=True,sortOrder="Descending",showLabels=False),
        {}, "Each line is one prompt. Expand it for the trace ID. The request filter applies to this history only. Prompt text stays private.",LOKI)
    board=dict(uid="relay-mcp",title="Relay MCP",tags=["Relay","MCP"],schemaVersion=39,refresh="10s",
        time={"from":"now-30m","to":"now"},panels=panels,
        templating={"list":[dict(type="textbox",name="request",label="Trace ID · history only",
            query="",current=dict(text="",value=""),options=[])]},
        links=[dict(type="link",title=title,url=url) for title,url in [
            ("All prompts","/d/relay-mcp/relay-mcp?var-request="),
            ("Open assistant","http://localhost:8080")]])
    Path(__file__).with_name("json").joinpath("relay-mcp.json").write_text(json.dumps(board,indent=2)+"\n")


if __name__=="__main__":
    build_mcp()
