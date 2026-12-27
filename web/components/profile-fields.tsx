"use client";

import { useState } from "react";

import { Choice, ErrorText, Field } from "@/components/form";
import { Problem, Waiting } from "@/components/states";
import { Input, Select } from "@/components/ui/input";
import { useLoaded } from "@/components/use-loaded";
import type { Address, City, Profile, ProfileOptions } from "@/lib/api";
import type { Problems } from "@/lib/profile-form";
import { ALLERGENS, DIETS } from "@/lib/words";

/** Loads the choices of a form: the diets, the allergens and the areas of each city. */
export function WithOptions({
  children,
}: {
  children: (options: ProfileOptions) => React.ReactNode;
}) {
  const { value, error, retry } = useLoaded<ProfileOptions>("/api/profile/options");
  if (error) return <Problem message={error.message} onRetry={retry} />;
  return value ? children(value) : <Waiting />;
}

type FieldsProps<Saved> = { options: ProfileOptions; problems: Problems; saved?: Saved };

export function NameField({ problems, saved }: Omit<FieldsProps<Profile>, "options">) {
  return (
    <Field label="Name" error={problems.name}>
      {(control) => (
        <Input
          {...control}
          name="name"
          autoComplete="name"
          maxLength={60}
          defaultValue={saved?.display_name}
        />
      )}
    </Field>
  );
}

/** What someone eats and may spend. Without `saved` nothing is chosen in advance: a wrong guess
 * here could end in a wrong dish. */
export function FoodFields({ options, problems, saved }: FieldsProps<Profile>) {
  return (
    <>
      <fieldset aria-describedby={problems.diet && "diet-error"} className="flex flex-col gap-2">
        <legend className="mb-2 font-medium">Diet</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {options.diets.map((diet, index) => (
            <Choice
              key={diet}
              type="radio"
              name="diet"
              value={diet}
              label={DIETS[diet].name}
              detail={DIETS[diet].detail}
              defaultChecked={saved?.diet === diet}
              data-invalid={problems.diet && index === 0 ? true : undefined}
            />
          ))}
        </div>
        {problems.diet && <ErrorText id="diet-error">{problems.diet}</ErrorText>}
      </fieldset>
      <fieldset>
        <legend className="mb-2 font-medium">Allergies (optional)</legend>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          {options.allergens.map((allergen) => (
            <Choice
              key={allergen}
              type="checkbox"
              name="allergens"
              value={allergen}
              label={ALLERGENS[allergen]}
              defaultChecked={saved?.allergens.includes(allergen)}
            />
          ))}
        </div>
      </fieldset>
      <Field
        label="Other allergies (optional)"
        hint="Separate them with commas. For anything our menus do not list, Genie can only warn you."
        error={problems.otherAllergens}
      >
        {(control) => (
          <Input
            {...control}
            name="otherAllergens"
            placeholder="sesame, mustard"
            defaultValue={saved?.unverified_allergens.join(", ")}
          />
        )}
      </Field>
      <Field
        label="Budget per order in ₹ (optional)"
        hint="Above this, Genie asks you a second time."
        error={problems.budget}
      >
        {(control) => (
          <Input
            {...control}
            name="budget"
            inputMode="numeric"
            placeholder="500"
            defaultValue={saved?.budget ?? undefined}
          />
        )}
      </Field>
    </>
  );
}

export function PlaceFields({ options, problems, saved }: FieldsProps<Address>) {
  const [city, setCity] = useState<City | "">(saved?.city ?? "");
  return (
    <>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="City" error={problems.city}>
          {(control) => (
            <Select
              {...control}
              name="city"
              value={city}
              onChange={(event) => setCity(event.target.value as City)}
            >
              <option value="" disabled>
                Choose a city
              </option>
              {Object.keys(options.localities).map((name) => (
                <option key={name}>{name}</option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Area">
          {(control) => (
            <Select
              {...control}
              key={city}
              name="locality"
              disabled={!city}
              defaultValue={city === saved?.city ? saved.locality : undefined}
            >
              {!city && <option value="">Choose a city first</option>}
              {city && options.localities[city]?.map((area) => <option key={area}>{area}</option>)}
            </Select>
          )}
        </Field>
      </div>
      <Field label="Address" hint="House number, street, landmark" error={problems.address}>
        {(control) => (
          <Input
            {...control}
            name="address"
            autoComplete="street-address"
            maxLength={200}
            defaultValue={saved?.address_line}
          />
        )}
      </Field>
    </>
  );
}
