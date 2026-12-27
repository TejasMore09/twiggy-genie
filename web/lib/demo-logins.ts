/** The shared accounts for trying Twiggy, as in the README. They are public on purpose. */
export const DEMO_PASSWORD = "order-with-genie";

export const DEMO_LOGINS = [
  { email: "veg@twiggy.example", eats: "Vegetarian, no peanuts, budget ₹500", city: "Bengaluru" },
  { email: "jain@twiggy.example", eats: "Jain, no tree nuts, budget ₹400", city: "Mumbai" },
  {
    email: "nonveg@twiggy.example",
    eats: "Everything except shellfish, no budget",
    city: "Chennai",
  },
] as const;
