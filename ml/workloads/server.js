// "web": an ordinary Node.js service. "busy": a Node.js job that computes all the time and logs now and then.
const http = require("http"), zlib = require("zlib"), crypto = require("crypto");
if (process.argv[2] === "web") {
  http.createServer((q, r) => {
    const rows = Array.from({ length: 300 }, (_, i) => ({ i, v: Math.random() })).sort((a, b) => a.v - b.v);
    r.end(JSON.stringify(rows));
  }).listen(8080);
} else {
  const step = () => {
    let s = 0;
    for (let i = 0; i < 3e6; i++) s += Math.sqrt(i) * Math.random();
    if (Math.random() < 0.3) zlib.gzip(crypto.randomBytes(200000), () => setImmediate(step)); else setImmediate(step);
  };
  setInterval(() => console.log("working"), 5000);
  step();
}
