"use client";

import { useCallback, useEffect, useState } from "react";

import { AuthLink, useLeaveWhenSignedIn } from "@/components/auth";
import {
  Choice,
  ErrorText,
  Field,
  FormError,
  PasswordInput,
  useFocusOnProblem,
  useSubmit,
} from "@/components/form";
import { useSession } from "@/components/session";
import { Problem, Waiting } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { ApiError, request, type City, type ProfileOptions } from "@/lib/api";
import { readSignUp, type Problems } from "@/lib/sign-up";
import { ALLERGENS, DIETS } from "@/lib/words";

type Loaded = ProfileOptions | ApiError | null;

export function SignUpForm() {
  const { refresh } = useSession();
  const [options, setOptions] = useState<Loaded>(null);
  const [problems, setProblems] = useState<Problems>({});
  const form = useFocusOnProblem(problems);
  useLeaveWhenSignedIn();

  const load = useCallback(() => {
    request<ProfileOptions>("GET", "/api/profile/options").then(setOptions, setOptions);
  }, []);
  useEffect(load, [load]);

  const { submit, error, isBusy, isWaiting, secondsLeft } = useSubmit(async () => {
    const { input, problems } = readSignUp(new FormData(form.current!));
    setProblems(problems);
    if (Object.keys(problems).length > 0) return;
    try {
      await request("POST", "/api/auth/signup", input);
    } catch (error) {
      if (!(error instanceof ApiError) || error.code !== "EMAIL_TAKEN") throw error;
      setProblems({ email: error.message });
      return;
    }
    await refresh();
  });

  return (
    <form
      ref={form}
      method="post"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
      className="flex flex-col gap-10"
    >
      <section className="flex flex-col gap-5">
        <h2 className="text-xl font-bold">Your login</h2>
        <Field label="Name" error={problems.name}>
          {(control) => <Input {...control} name="name" autoComplete="name" maxLength={60} />}
        </Field>
        <Field label="Email" error={problems.email}>
          {(control) => (
            <Input {...control} name="email" type="email" autoComplete="email" spellCheck={false} />
          )}
        </Field>
        <Field label="Password" hint="At least 8 characters" error={problems.password}>
          {(control) => <PasswordInput {...control} autoComplete="new-password" />}
        </Field>
      </section>

      {options === null && <Waiting />}
      {options instanceof ApiError && (
        <Problem
          message={options.message}
          onRetry={() => {
            setOptions(null);
            load();
          }}
        />
      )}
      {options && !(options instanceof ApiError) && (
        <>
          <FoodSection options={options} problems={problems} />
          <AddressSection options={options} problems={problems} />
          <div className="flex flex-col gap-4">
            <FormError error={error} secondsLeft={secondsLeft} />
            <Button type="submit" disabled={isBusy || isWaiting}>
              {isBusy ? "Creating your account…" : "Create account"}
            </Button>
          </div>
        </>
      )}
      <p className="flex flex-wrap items-center gap-x-2">
        Already have an account? <AuthLink path="/login">Log in</AuthLink>
      </p>
    </form>
  );
}

type SectionProps = { options: ProfileOptions; problems: Problems };

function FoodSection({ options, problems }: SectionProps) {
  return (
    <section className="flex flex-col gap-5">
      <div className="flex flex-col gap-1">
        <h2 className="text-xl font-bold">What you eat</h2>
        <p className="text-muted-foreground">Genie checks every dish against this.</p>
      </div>
      {/* Nothing is chosen in advance: a wrong guess here could end in a wrong dish. */}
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
            />
          ))}
        </div>
      </fieldset>
      <Field
        label="Other allergies (optional)"
        hint="Separate them with commas. Our menus do not list these, so Genie can only warn you."
        error={problems.otherAllergens}
      >
        {(control) => <Input {...control} name="otherAllergens" placeholder="sesame, mustard" />}
      </Field>
      <Field
        label="Budget per order in ₹ (optional)"
        hint="Above this, Genie asks you a second time."
        error={problems.budget}
      >
        {(control) => <Input {...control} name="budget" inputMode="numeric" placeholder="500" />}
      </Field>
    </section>
  );
}

function AddressSection({ options, problems }: SectionProps) {
  const [city, setCity] = useState<City | "">("");
  return (
    <section className="flex flex-col gap-5">
      <h2 className="text-xl font-bold">Where we deliver</h2>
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
            <Select {...control} key={city} name="locality" disabled={!city}>
              {!city && <option value="">Choose a city first</option>}
              {city && options.localities[city]?.map((area) => <option key={area}>{area}</option>)}
            </Select>
          )}
        </Field>
      </div>
      <Field label="Address" hint="House number, street, landmark" error={problems.address}>
        {(control) => (
          <Input {...control} name="address" autoComplete="street-address" maxLength={200} />
        )}
      </Field>
    </section>
  );
}
