// A very small Postgres client: plain queries, no password, text results. Supplied, no need to edit.
import net from 'node:net';

export async function connect(host = 'postgres', user = 'lab') {
  const socket = net.connect(5432, host);
  let buffer = Buffer.alloc(0), waiting = null, rows = [], columns = [], failure = null;
  const frame = (type, body) => {
    const head = Buffer.alloc(4);
    head.writeInt32BE(body.length + 4);
    return Buffer.concat([Buffer.from(type), head, body]);
  };
  socket.on('error', (error) => waiting?.reject(error));
  socket.on('data', (chunk) => {
    buffer = Buffer.concat([buffer, chunk]);
    while (buffer.length >= 5 && buffer.length > buffer.readInt32BE(1)) {
      const type = String.fromCharCode(buffer[0]), size = buffer.readInt32BE(1) + 1;
      const body = buffer.subarray(5, size);
      buffer = buffer.subarray(size);
      if (type === 'T') {
        columns = [];
        for (let i = 0, at = 2; i < body.readInt16BE(0); i++) {
          const end = body.indexOf(0, at);
          columns.push(body.toString('utf8', at, end));
          at = end + 19;
        }
      } else if (type === 'D') {
        const row = {};
        let at = 2;
        for (const name of columns) {
          const length = body.readInt32BE(at);
          at += 4;
          row[name] = length < 0 ? null : body.toString('utf8', at, at + length);
          at += Math.max(length, 0);
        }
        rows.push(row);
      } else if (type === 'E') {
        const text = body.toString().split('\0').find((part) => part.startsWith('M'));
        failure = new Error(text?.slice(1) ?? 'database error');
      } else if (type === 'Z') {
        const { resolve, reject } = waiting;
        const result = rows, error = failure;
        rows = []; failure = null; waiting = null;
        error ? reject(error) : resolve(result);
      }
    }
  });
  const reply = () => new Promise((resolve, reject) => (waiting = { resolve, reject }));
  const ready = reply();
  socket.on('connect', () => socket.write(frame('', Buffer.from(`\0\x03\0\0user\0${user}\0\0`))));
  await ready;
  const quote = (v) => (v === null || v === undefined ? 'NULL' : `'${String(v).replaceAll("'", "''")}'`);
  return {
    // query`SELECT * FROM t WHERE id = ${id}` quotes every value
    query(strings, ...values) {
      const text = strings.reduce((all, part, i) => all + part + (i < values.length ? quote(values[i]) : ''), '');
      const answer = reply();
      socket.write(frame('Q', Buffer.from(text + '\0')));
      return answer;
    },
    close: () => socket.end(),
  };
}
