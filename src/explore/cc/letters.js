// Keep the original heading in the plain-text storage format.
export function readLetter(text){
  const heading = /^([^\r\n]{1,80})的信\r?\n\r?\n/u.exec(text);
  if(!heading || !heading[1].trim() || !text.slice(heading[0].length).trim()) return {text};
  return {author:heading[1].trim(), text:text.slice(heading[0].length)};
}

export function writeLetter({author,text}){
  return author?.trim() ? author.trim()+'的信\n\n'+text : text;
}

export async function loadLetters(signal){
  const response = await fetch('assets/uploads/cc-letters.txt',{signal,cache:'no-store'});
  if(response.status===404) return {};
  if(!response.ok) throw new Error('读取来信失败');
  const raw = (await response.text()).replace(/\r\n?/g,'\n').trim();
  const notes = raw.split(/\n{3,}(?=[^\n]{1,80}的信\n\n)/u).map(text=>({text}));
  if(notes.some(({text})=>!readLetter(text).author || text.length>10000)){
    throw new Error('来信格式有误');
  }
  return {notes};
}
