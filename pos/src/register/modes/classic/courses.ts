// One colour per course, by position, shared by the course column and the item keys.
const STRIPES = [
  'border-s-blue-600', 'border-s-emerald-600', 'border-s-amber-500', 'border-s-violet-600',
  'border-s-rose-600', 'border-s-cyan-600', 'border-s-orange-600', 'border-s-lime-600',
];

export const courseStripe = (courses: { name: string }[], name?: string): string | undefined => {
  const index = courses.findIndex(course => course.name === name);
  return index < 0 ? undefined : STRIPES[index % STRIPES.length];
};
