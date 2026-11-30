function parseRoster(text) {
  const people = [];
  const seen = new Set();
  for (const line of text.split(/\r?\n/)) {
    if (!line.trim()) continue;
    const parts = line.split(',').map(part => part.trim());
    if (parts.length !== 2 || parts.some(value => !value)) {
      throw new Error('请检查格式，每行需要一个编号和一个姓名。');
    }
    const [id, name] = parts;
    if (seen.has(id)) throw new Error('名册中有重复编号：' + id);
    seen.add(id);
    people.push({ id, name });
  }
  if (!people.length) throw new Error('请先填入员工编号与姓名。');
  return people;
}
