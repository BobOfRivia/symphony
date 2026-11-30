const store = 'banbu.schedule.v1';
const tbody = document.querySelector('tbody');
const save = document.querySelector('#save');
const feedback = document.querySelector('#feedback');
let people = JSON.parse(localStorage.getItem(store) || '[]');

function render() {
  tbody.replaceChildren();
  for (const person of people) {
    const row = tbody.insertRow();
    row.insertCell().textContent = person.id;
    row.insertCell().textContent = person.name;
    const select = document.createElement('select');
    select.setAttribute('aria-label', person.id + ' 班次');
    for (const shift of ['未排班', '早班', '晚班']) select.add(new Option(shift, shift));
    select.value = person.shift || '未排班';
    select.onchange = () => { person.shift = select.value; feedback.textContent = '班次已调整，等待保存。'; };
    row.insertCell().append(select);
  }
  document.querySelector('#empty').hidden = people.length > 0;
  document.querySelector('#count').textContent = people.length + ' 人';
  save.disabled = people.length === 0;
}

document.querySelector('#import').onsubmit = event => {
  event.preventDefault();
  try {
    const old = new Map(people.map(person => [person.id, person.shift]));
    people = parseRoster(document.querySelector('#csv').value)
      .map(person => ({ ...person, shift: old.get(person.id) || '未排班' }));
    render();
    feedback.textContent = '已导入 ' + people.length + ' 人。';
  } catch (error) {
    feedback.textContent = error.message;
  }
};
save.onclick = () => {
  localStorage.setItem(store, JSON.stringify(people));
  feedback.textContent = '排班已保存。';
};
render();
