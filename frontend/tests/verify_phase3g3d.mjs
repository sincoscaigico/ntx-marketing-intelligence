import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

// ============================================================================
// Portable Path Resolution (Zero Local Absolute Paths / Zero Scratch Dependency)
// ============================================================================
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const repoFrontend = path.resolve(__dirname, "..");
const repoRoot = path.resolve(repoFrontend, "..");

const esbuildEntry = path.join(repoFrontend, "node_modules", "esbuild", "lib", "main.js");
if (!fs.existsSync(esbuildEntry)) {
  console.error(
    `[FATAL] esbuild not found at ${esbuildEntry}. Run "npm install" inside frontend/ first.`
  );
  process.exit(1);
}
const esbuild = await import(pathToFileURL(esbuildEntry).href);

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "mip-verify-3g3d-"));
const bundleOut = path.join(tmpDir, "phase3g3d_sim_bundle.mjs");

let exitCode = 0;

try {
  await esbuild.build({
    stdin: {
      contents: `
        export * from "./src/types/auth.ts";
        export * from "./src/types/admin.ts";
        export * from "./src/types/api.ts";
        export * from "./src/services/permissions.ts";
        export * from "./src/services/adminService.ts";
        export * from "./src/features/admin/adminAccess.ts";
        export * from "./src/features/admin/simulation/adminUserFixtures.ts";
        export * from "./src/features/admin/simulation/adminEmployeeFixtures.ts";
        export * from "./src/features/admin/simulation/adminRolePermissionFixtures.ts";
        export * from "./src/features/admin/simulation/adminSimulationRoleStore.ts";
        export * from "./src/features/admin/simulation/adminUserLifecycleSimulation.ts";
        export * from "./src/features/admin/simulation/adminEmployeeSimulation.ts";
        export * from "./src/features/admin/simulation/adminRolePermissionSimulation.ts";
        export * from "./src/features/admin/simulation/adminSimulationCoordinator.ts";
      `,
      resolveDir: repoFrontend,
      loader: "ts",
    },
    bundle: true,
    format: "esm",
    platform: "node",
    jsx: "automatic",
    mainFields: ["module", "main"],
    define: {
      "import.meta.env.VITE_API_BASE_URL": '"/api/v1"',
    },
    outfile: bundleOut,
  });

  const mod = await import(pathToFileURL(bundleOut).href);

  // ==========================================================================
  // 0. Network Isolation Spy — ZERO real fetch() calls permitted
  // ==========================================================================
  let networkFetchCalls = 0;
  globalThis.fetch = async (url, init) => {
    networkFetchCalls += 1;
    throw new Error(`FORBIDDEN REAL NETWORK CALL: ${init?.method ?? "GET"} ${String(url)}`);
  };

  const results = [];
  async function runTest(id, name, fn) {
    try {
      await fn();
      results.push({ id, name, pass: true });
      console.log(`[PASS] ${id}: ${name}`);
    } catch (err) {
      results.push({ id, name, pass: false, error: err?.message ?? String(err) });
      console.error(`[FAIL] ${id}: ${name}\n   -> ${err?.stack ?? err}`);
    }
  }

  function createIsolatedHarness(simulatedLatencyMs = 0) {
    const roleStore = mod.createAdminSimulationRoleStore();
    const userSim = mod.createAdminUserLifecycleSimulator({ simulatedLatencyMs, roleStore });
    const empSim = mod.createAdminEmployeeSimulator({ simulatedLatencyMs, userSimulator: userSim });
    const roleSim = mod.createAdminRolePermissionSimulator({
      simulatedLatencyMs,
      roleStore,
      userSimulator: userSim,
    });
    const coordinator = mod.createAdminSimulationCoordinator({
      roleStore,
      userSim,
      empSim,
      roleSim,
    });
    const actor = () => userSim.getCurrentSimulationActor(true);
    return { roleStore, userSim, empSim, roleSim, coordinator, actor };
  }

  async function expectApiError(promise, expectedStatus, label) {
    let caught = null;
    try {
      await promise;
    } catch (err) {
      caught = err;
    }
    assert.ok(caught, `${label}: expected error status ${expectedStatus}, but succeeded`);
    assert.equal(
      caught.status,
      expectedStatus,
      `${label}: expected status ${expectedStatus}, got ${caught.status} (${caught.message})`
    );
    return caught;
  }

  // ==========================================================================
  // F-01: Post-Await TOCTOU Authorization Race Across ALL 9 Mutation Methods
  // ==========================================================================

  async function runDeterministicDemotionRace({
    setup,
    invokeTarget,
    verifyUnchanged,
    label,
  }) {
    const harness = createIsolatedHarness(25);
    if (setup) {
      await setup(harness);
    }
    const actorBefore = harness.actor();
    assert.ok(actorBefore && actorBefore.role_code === "ADMIN", `${label}: actor must start ADMIN`);

    // Step 1: Start self-demotion FIRST (resolves at ~t=25ms)
    const demotePromise = harness.userSim.changeUserRole(
      mod.SIMULATION_ACTOR_ID,
      { role_code: "SALES_STAFF" },
      actorBefore
    );

    // Step 2: Wait 10ms (actor #1 is STILL ADMIN so pre-await passes),
    // then start target mutation (suspends until ~t=35ms, AFTER demotion lands at t=25ms)
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(
      harness.actor()?.role_code,
      "ADMIN",
      `${label}: actor #1 must STILL be ADMIN when target starts (proving pre-await passed and post-await caught race)`
    );
    const targetPromise = invokeTarget(harness, actorBefore);

    const demoted = await demotePromise;
    assert.equal(demoted.data.role_code, "SALES_STAFF", `${label}: demotion must succeed first`);

    // Target mutation MUST fail closed at post-await re-check with 403
    await expectApiError(targetPromise, 403, label);

    if (verifyUnchanged) {
      verifyUnchanged(harness);
    }
  }

  await runTest("F01-1", "TOCTOU race on User.createUser fails closed (403) with zero state mutation", async () => {
    await runDeterministicDemotionRace({
      label: "createUser TOCTOU",
      invokeTarget: ({ userSim }, actorBefore) =>
        userSim.createUser(
          {
            email: "toctou.create@mip-sim.example.invalid",
            password: "SimTestPassword#2026",
            full_name: "Synthetic TOCTOU Create",
            phone: "+84-000-000-701",
            role_code: "SALES_STAFF",
            is_active: true,
          },
          actorBefore
        ),
      verifyUnchanged: ({ userSim }) => {
        assert.equal(userSim.getSnapshot().length, 5, "No user may be created after post-await 403");
      },
    });
  });

  await runTest("F01-2", "TOCTOU race on User.updateUser fails closed (403) with zero state mutation", async () => {
    await runDeterministicDemotionRace({
      label: "updateUser TOCTOU",
      invokeTarget: ({ userSim }, actorBefore) =>
        userSim.updateUser(3, { full_name: "Synthetic Race Overwrite" }, actorBefore),
      verifyUnchanged: ({ userSim }) => {
        const u3 = userSim.getSnapshot().find((u) => u.id === 3);
        assert.notEqual(u3.full_name, "Synthetic Race Overwrite");
      },
    });
  });

  await runTest("F01-3", "TOCTOU race on User.changeUserRole fails closed (403) with zero state mutation", async () => {
    await runDeterministicDemotionRace({
      label: "changeUserRole TOCTOU",
      invokeTarget: ({ userSim }, actorBefore) =>
        userSim.changeUserRole(4, { role_code: "MARKETING_ANALYST" }, actorBefore),
      verifyUnchanged: ({ userSim }) => {
        const u4 = userSim.getSnapshot().find((u) => u.id === 4);
        assert.equal(u4.role_code, "SALES_STAFF");
      },
    });
  });

  await runTest("F01-4", "TOCTOU race on User.activateUser fails closed (403) with zero state mutation", async () => {
    await runDeterministicDemotionRace({
      label: "activateUser TOCTOU",
      setup: async ({ userSim, actor }) => {
        await userSim.deactivateUser(4, actor());
      },
      invokeTarget: ({ userSim }, actorBefore) => userSim.activateUser(4, actorBefore),
      verifyUnchanged: ({ userSim }) => {
        const u4 = userSim.getSnapshot().find((u) => u.id === 4);
        assert.equal(u4.is_active, false);
      },
    });
  });

  await runTest("F01-5", "TOCTOU race on User.deactivateUser fails closed (403) with zero state mutation", async () => {
    await runDeterministicDemotionRace({
      label: "deactivateUser TOCTOU",
      invokeTarget: ({ userSim }, actorBefore) => userSim.deactivateUser(3, actorBefore),
      verifyUnchanged: ({ userSim }) => {
        const u3 = userSim.getSnapshot().find((u) => u.id === 3);
        assert.equal(u3.is_active, true);
      },
    });
  });

  await runTest("F01-6", "TOCTOU race on User.unlockUser fails closed (403) with zero state mutation", async () => {
    await runDeterministicDemotionRace({
      label: "unlockUser TOCTOU",
      invokeTarget: ({ userSim }, actorBefore) => userSim.unlockUser(5, actorBefore),
      verifyUnchanged: ({ userSim }) => {
        const u5 = userSim.getSnapshot().find((u) => u.id === 5);
        assert.equal(u5.is_locked, true);
        assert.ok(u5.failed_login_attempts > 0);
      },
    });
  });

  await runTest("F01-7", "TOCTOU race on User.resetUserPassword fails closed (403) with zero state mutation", async () => {
    await runDeterministicDemotionRace({
      label: "resetUserPassword TOCTOU",
      invokeTarget: ({ userSim }, actorBefore) =>
        userSim.resetUserPassword(5, { new_password: "SimResetPassword#2026" }, actorBefore),
      verifyUnchanged: ({ userSim }) => {
        const u5 = userSim.getSnapshot().find((u) => u.id === 5);
        assert.equal(u5.is_locked, true, "Password reset must not unlock #5 when post-await fails");
      },
    });
  });

  await runTest("F01-8", "TOCTOU race on Employee.createEmployee fails closed (403) on demotion AND (409) on concurrent 1:1 link", async () => {
    await runDeterministicDemotionRace({
      label: "createEmployee TOCTOU demotion",
      invokeTarget: ({ empSim }, actorBefore) =>
        empSim.createEmployee(
          {
            user_id: 2,
            employee_code: "SIM_EMP_901",
            full_name: "Synthetic Race Emp",
            department: "Operations",
            job_title: "Synthetic Specialist",
            phone: "+84-000-000-901",
            max_active_leads: 15,
            is_available: true,
          },
          actorBefore
        ),
      verifyUnchanged: ({ empSim }) => {
        assert.equal(empSim.getSnapshot().length, 3);
      },
    });

    const h = createIsolatedHarness(25);
    const a = h.actor();
    const first = h.empSim.createEmployee(
      {
        user_id: 2,
        employee_code: "SIM_EMP_902",
        full_name: "Synthetic First Link",
        department: "Operations",
        job_title: "Specialist",
        phone: null,
        max_active_leads: 10,
        is_available: true,
      },
      a
    );
    await new Promise((r) => setTimeout(r, 10));
    const secondRejection = expectApiError(
      h.empSim.createEmployee(
        {
          user_id: 2,
          employee_code: "SIM_EMP_903",
          full_name: "Synthetic Duplicate Link",
          department: "Operations",
          job_title: "Specialist",
          phone: null,
          max_active_leads: 10,
          is_available: true,
        },
        a
      ),
      409,
      "createEmployee concurrent 1:1 link race"
    );
    await first;
    await secondRejection;
    assert.equal(h.empSim.getSnapshot().length, 4);
  });

  await runTest("F01-9", "TOCTOU race on Employee.updateEmployee fails closed (403) on demotion AND mid-flight permission revocation", async () => {
    await runDeterministicDemotionRace({
      label: "updateEmployee TOCTOU demotion",
      invokeTarget: ({ empSim }, actorBefore) =>
        empSim.updateEmployee(102, { department: "Race Overwrite Dept" }, actorBefore),
      verifyUnchanged: ({ empSim }) => {
        const emp102 = empSim.getSnapshot().find((e) => e.id === 102);
        assert.notEqual(emp102.department, "Race Overwrite Dept");
      },
    });

    const h = createIsolatedHarness(30);
    const actorBefore = h.actor();
    const updatePromise = h.empSim.updateEmployee(
      102,
      { department: "Should Not Apply" },
      actorBefore
    );
    await new Promise((r) => setTimeout(r, 10));
    const adminRole = h.roleStore.getRoleByCode("ADMIN");
    h.roleStore.replaceRolePermissions(
      adminRole.id,
      adminRole.permissions.filter((p) => p !== "iam:employee:manage")
    );
    await expectApiError(updatePromise, 403, "updateEmployee mid-flight permission revocation");
    assert.notEqual(
      h.empSim.getSnapshot().find((e) => e.id === 102).department,
      "Should Not Apply"
    );
  });

  // ==========================================================================
  // F-02: Role-Permission Single Source of Truth & Cross-Simulator Propagation
  // ==========================================================================

  await runTest("F02-1", "Role-Permission updates propagate immediately to existing users, newly created users, role-changed users, and Employee actor auth", async () => {
    const { roleStore, userSim, empSim, roleSim, actor } = createIsolatedHarness(0);
    const salesMgrRole = roleStore.getRoleByCode("SALES_MANAGER");
    assert.ok(salesMgrRole, "SALES_MANAGER role must exist");
    assert.ok(
      !salesMgrRole.permissions.includes("iam:employee:manage"),
      "Baseline SALES_MANAGER does not hold iam:employee:manage"
    );

    const grantedPerms = [...salesMgrRole.permissions, "iam:employee:manage"];
    await roleSim.updateRolePermissions(
      salesMgrRole.id,
      { permission_codes: grantedPerms },
      actor()
    );

    const u3AfterGrant = (await userSim.getUserDetail(3)).data;
    assert.ok(
      u3AfterGrant.permissions.includes("iam:employee:manage"),
      "Existing SALES_MANAGER user #3 must immediately inherit iam:employee:manage"
    );

    const createdRes = await userSim.createUser(
      {
        email: "new.sm@mip-sim.example.invalid",
        password: "SimTestPassword#2026",
        full_name: "Synthetic New Sales Mgr",
        phone: "+84-000-000-222",
        role_code: "SALES_MANAGER",
        is_active: true,
      },
      actor()
    );
    assert.ok(
      createdRes.data.permissions.includes("iam:employee:manage"),
      "Newly created SALES_MANAGER must receive live roleStore permissions"
    );

    const changedRes = await userSim.changeUserRole(
      4,
      { role_code: "SALES_MANAGER" },
      actor()
    );
    assert.ok(
      changedRes.data.permissions.includes("iam:employee:manage"),
      "Role-changed user must receive live roleStore permissions"
    );

    await userSim.changeUserRole(mod.SIMULATION_ACTOR_ID, { role_code: "SALES_MANAGER" }, actor());
    const demotedActor = empSim.getCurrentSimulationActor(true);
    assert.equal(demotedActor.role_code, "SALES_MANAGER");
    assert.ok(demotedActor.permissions.includes("iam:employee:manage"));
    const empUpdOk = await empSim.updateEmployee(102, { max_active_leads: 35 }, demotedActor);
    assert.equal(empUpdOk.data.max_active_leads, 35);

    roleStore.replaceRolePermissions(salesMgrRole.id, salesMgrRole.permissions);
    const revokedActor = empSim.getCurrentSimulationActor(true);
    assert.ok(!revokedActor.permissions.includes("iam:employee:manage"));
    await expectApiError(
      empSim.updateEmployee(102, { max_active_leads: 40 }, revokedActor),
      403,
      "Employee mutation after revoking iam:employee:manage from actor's role"
    );
  });

  await runTest("F02-2", "Single-role reset restores only that role and propagates back to its users without disturbing other roles", async () => {
    const { roleStore, userSim, roleSim, actor } = createIsolatedHarness(0);
    const smRole = roleStore.getRoleByCode("SALES_MANAGER");
    const staffRole = roleStore.getRoleByCode("SALES_STAFF");

    await roleSim.updateRolePermissions(
      smRole.id,
      { permission_codes: [...smRole.permissions, "iam:employee:manage"] },
      actor()
    );
    await roleSim.updateRolePermissions(
      staffRole.id,
      { permission_codes: [...staffRole.permissions, "analytics:campaign:read"] },
      actor()
    );

    roleSim.resetRolePermissions(smRole.id);
    const u3 = (await userSim.getUserDetail(3)).data;
    const u4 = (await userSim.getUserDetail(4)).data;
    assert.ok(!u3.permissions.includes("iam:employee:manage"), "SALES_MANAGER user #3 reverted");
    assert.ok(
      u4.permissions.includes("analytics:campaign:read"),
      "SALES_STAFF user #4 must remain modified after single-role reset of SALES_MANAGER"
    );
  });

  await runTest("F02-3", "RoleStore subscribe/unsubscribe prevents leaked listeners and preserves custom initialUsers permissions", async () => {
    const roleStore = mod.createAdminSimulationRoleStore();
    const events = [];
    const unsubscribe = roleStore.subscribe((ev) => events.push(ev));

    const staffRole = roleStore.getRoleByCode("SALES_STAFF");
    roleStore.replaceRolePermissions(staffRole.id, [
      ...staffRole.permissions,
      "analytics:campaign:read",
    ]);
    assert.equal(events.length, 1, "Subscribed listener receives role_updated event");
    assert.equal(events[0].kind, "role_updated");

    unsubscribe();
    roleStore.resetRole(staffRole.id);
    assert.equal(events.length, 1, "Unsubscribed listener must receive zero further events");

    // Verify custom initialUsers permission overrides remain intact until a roleStore mutation occurs
    const customUser = {
      ...mod.createInitialSyntheticAdminUsers()[0],
      permissions: ["iam:user:manage", "custom:test:sentinel"],
    };
    const customUserSim = mod.createAdminUserLifecycleSimulator({
      simulatedLatencyMs: 0,
      roleStore,
      initialUsers: [customUser],
    });
    assert.ok(
      customUserSim.getSnapshot()[0].permissions.includes("custom:test:sentinel"),
      "Custom initialUsers permissions must be preserved at initialization"
    );
  });

  // ==========================================================================
  // F-03: Unified Reset Coordinator (Zero Orphan Employees, Exact Baseline)
  // ==========================================================================

  await runTest("F03-1", "Unified resetAllAdminSimulations resets Users, Employees, and Role-Permissions atomically with zero dangling links and idempotency", async () => {
    const { roleStore, userSim, empSim, roleSim, coordinator, actor } = createIsolatedHarness(0);

    const newUser = await userSim.createUser(
      {
        email: "orphan.check@mip-sim.example.invalid",
        password: "SimTestPassword#2026",
        full_name: "Synthetic Orphan Check",
        phone: "+84-000-000-333",
        role_code: "SALES_STAFF",
        is_active: true,
      },
      actor()
    );
    await empSim.createEmployee(
      {
        user_id: newUser.data.id,
        employee_code: "SIM_EMP_888",
        full_name: "Synthetic Orphan Check",
        department: "Sales",
        job_title: "Rep",
        phone: "+84-000-000-333",
        max_active_leads: 15,
        is_available: true,
      },
      actor()
    );
    const staffRole = roleStore.getRoleByCode("SALES_STAFF");
    await roleSim.updateRolePermissions(
      staffRole.id,
      { permission_codes: [...staffRole.permissions, "analytics:campaign:read"] },
      actor()
    );
    await userSim.changeUserRole(mod.SIMULATION_ACTOR_ID, { role_code: "SALES_STAFF" }, actor());

    coordinator.resetAllAdminSimulations();

    const usersAfter = userSim.getSnapshot();
    const empsAfter = empSim.getSnapshot();
    const rolesAfter = roleStore.getRoles();
    const initialRoles = roleStore.getInitialRoles();

    assert.equal(usersAfter.length, 5, "Users restored to 5 baseline fixtures");
    assert.equal(empsAfter.length, 3, "Employees restored to 3 baseline fixtures");
    for (const emp of empsAfter) {
      const linked = usersAfter.find((u) => u.id === emp.user_id);
      assert.ok(linked, `Zero dangling Employee: user_id=${emp.user_id} must exist`);
      assert.equal(linked.employee_code, emp.employee_code, "1:1 employee_code match");
    }
    for (const user of usersAfter) {
      if (user.employee_id !== null) {
        const linkedEmp = empsAfter.find((e) => e.id === user.employee_id);
        assert.ok(linkedEmp, `Zero dangling User.employee_id=${user.employee_id}`);
        assert.equal(linkedEmp.user_id, user.id, "Exact bidirectional 1:1 linkage");
      }
    }
    assert.equal(
      userSim.getCurrentSimulationActor(true)?.role_code,
      "ADMIN",
      "Actor #1 restored to ADMIN"
    );
    for (const role of rolesAfter) {
      const base = initialRoles.find((r) => r.id === role.id);
      assert.deepEqual(role.permissions, base.permissions, `Role ${role.code} restored to canonical`);
    }

    coordinator.resetAllAdminSimulations();
    assert.equal(userSim.getSnapshot().length, 5);
    assert.equal(empSim.getSnapshot().length, 3);
    assert.equal(empSim.listEligibleUsersForEmployee().length, 2);
  });

  await runTest("F03-2", "Rapid repeated singleton resets across Users, Employees & Roles produce identical pristine baseline with zero dangling state", async () => {
    mod.resetAllAdminSimulations();
    const singletonActor = mod.adminUserLifecycleSimulation.getCurrentSimulationActor(true);
    await mod.adminUserLifecycleSimulation.updateUser(
      3,
      { full_name: "Synthetic Singleton Mutation" },
      singletonActor
    );
    const staffRole = mod.adminSimulationRoleStore.getRoleByCode("SALES_STAFF");
    await mod.adminRolePermissionSimulation.updateRolePermissions(
      staffRole.id,
      { permission_codes: [...staffRole.permissions, "analytics:campaign:read"] },
      singletonActor
    );

    // Call unified singleton reset 3 times back-to-back
    mod.resetAllAdminSimulations();
    mod.resetAllAdminSimulations();
    mod.resetAllAdminSimulations();

    const users = mod.adminUserLifecycleSimulation.getSnapshot();
    const emps = mod.adminEmployeeSimulation.getSnapshot();
    const roles = mod.adminSimulationRoleStore.getRoles();
    const initRoles = mod.adminSimulationRoleStore.getInitialRoles();

    assert.equal(users.length, 5);
    assert.equal(emps.length, 3);
    assert.equal(roles.length, 4);
    assert.notEqual(
      users.find((u) => u.id === 3).full_name,
      "Synthetic Singleton Mutation"
    );
    for (const r of roles) {
      const base = initRoles.find((b) => b.id === r.id);
      assert.deepEqual(r.permissions, base.permissions);
    }
  });

  // ==========================================================================
  // F-04: User -> Employee full_name & phone Cascade (Backend Contract Parity)
  // ==========================================================================

  await runTest("F04-1", "User.updateUser cascades full_name and/or phone to linked Employee without overwriting unchanged fields or fabricating Employees", async () => {
    const { userSim, empSim, coordinator, actor } = createIsolatedHarness(0);
    const emp102Init = empSim.getSnapshot().find((e) => e.id === 102);
    assert.equal(emp102Init.user_id, 3);
    const origPhone = emp102Init.phone;

    await userSim.updateUser(3, { full_name: "Synthetic Manager Renamed" }, actor());
    let emp102 = (await empSim.getEmployeeDetail(102)).data;
    assert.equal(emp102.full_name, "Synthetic Manager Renamed");
    assert.equal(emp102.phone, origPhone, "Unchanged phone must not be overwritten");

    await userSim.updateUser(3, { phone: "+84-000-000-777" }, actor());
    emp102 = (await empSim.getEmployeeDetail(102)).data;
    assert.equal(emp102.full_name, "Synthetic Manager Renamed");
    assert.equal(emp102.phone, "+84-000-000-777");

    await userSim.updateUser(3, { phone: null }, actor());
    emp102 = (await empSim.getEmployeeDetail(102)).data;
    assert.equal(emp102.full_name, "Synthetic Manager Renamed");
    assert.equal(emp102.phone, null, "Clearing phone to null must cascade to Employee");

    await userSim.updateUser(
      3,
      { full_name: "Demo Manager Both", phone: "+84-000-000-888" },
      actor()
    );
    emp102 = (await empSim.getEmployeeDetail(102)).data;
    assert.equal(emp102.full_name, "Demo Manager Both");
    assert.equal(emp102.phone, "+84-000-000-888");

    const empCountBefore = empSim.getSnapshot().length;
    await userSim.updateUser(
      2,
      { full_name: "Synthetic Backup Updated", phone: "+84-000-000-202" },
      actor()
    );
    assert.equal(
      empSim.getSnapshot().length,
      empCountBefore,
      "Must not fabricate Employee for unlinked User"
    );

    coordinator.resetAllAdminSimulations();
    const emp102Reset = (await empSim.getEmployeeDetail(102)).data;
    assert.equal(emp102Reset.full_name, emp102Init.full_name);
    assert.equal(emp102Reset.phone, origPhone);

    await userSim.updateUser(3, { full_name: "Synthetic Post Reset Cascade" }, actor());
    assert.equal(
      (await empSim.getEmployeeDetail(102)).data.full_name,
      "Synthetic Post Reset Cascade",
      "Cascade listener must remain active after unified reset"
    );
  });

  await runTest("F04-2", "User profile cascade onUserProfileUpdated unsubscribe stops notifications cleanly with zero recursion", async () => {
    const { userSim, actor } = createIsolatedHarness(0);
    const seen = [];
    const unsubscribe = userSim.onUserProfileUpdated((userId, fields) => {
      seen.push({ userId, fields });
    });

    await userSim.updateUser(3, { full_name: "Synthetic Cascade Watch 1" }, actor());
    assert.equal(seen.length, 1);
    assert.deepEqual(seen[0], { userId: 3, fields: { full_name: "Synthetic Cascade Watch 1" } });

    unsubscribe();
    await userSim.updateUser(3, { full_name: "Synthetic Cascade Watch 2" }, actor());
    assert.equal(seen.length, 1, "Unsubscribed cascade listener must not receive further updates");
  });

  // ==========================================================================
  // F-06: Pydantic extra="forbid" Validation Across All 4 3G.3A Payload Mutations
  // ==========================================================================

  await runTest("F06-1", 'All 4 User Lifecycle payload mutations reject unknown keys (extra="forbid" -> 422) with zero state mutation', async () => {
    const { userSim, actor } = createIsolatedHarness(0);
    const a = actor();

    await expectApiError(
      userSim.createUser(
        {
          email: "extra.forbid@mip-sim.example.invalid",
          password: "SimTestPassword#2026",
          full_name: "Synthetic Extra Field",
          phone: null,
          role_code: "SALES_STAFF",
          is_active: true,
          is_superuser: true,
        },
        a
      ),
      422,
      "createUser extra=forbid"
    );
    assert.equal(userSim.getSnapshot().length, 5);

    await expectApiError(
      userSim.updateUser(4, { full_name: "Synthetic Hack", role_code: "ADMIN" }, a),
      422,
      "updateUser extra=forbid role_code"
    );
    await expectApiError(
      userSim.updateUser(4, { email: "hack@mip-sim.example.invalid" }, a),
      422,
      "updateUser extra=forbid email"
    );
    const u4After = (await userSim.getUserDetail(4)).data;
    assert.equal(u4After.role_code, "SALES_STAFF");
    assert.notEqual(u4After.full_name, "Synthetic Hack");

    await expectApiError(
      userSim.changeUserRole(4, { role_code: "MARKETING_ANALYST", permissions: ["iam:user:manage"] }, a),
      422,
      "changeUserRole extra=forbid"
    );
    assert.equal((await userSim.getUserDetail(4)).data.role_code, "SALES_STAFF");

    await expectApiError(
      userSim.resetUserPassword(5, { new_password: "SimResetPassword#2026", is_locked: false }, a),
      422,
      "resetUserPassword extra=forbid"
    );
    assert.equal((await userSim.getUserDetail(5)).data.is_locked, true);
  });

  // ==========================================================================
  // F-07: Linked-User Inactive Map + Catch Handler Actor Refresh Verification
  // ==========================================================================

  await runTest("F07-1", "Deactivating a linked User exposes User.is_active=false via getLinkedUserActiveMap() while preserving independent Employee.is_active=true", async () => {
    const { userSim, empSim, actor } = createIsolatedHarness(0);
    await userSim.deactivateUser(3, actor());

    const u3 = (await userSim.getUserDetail(3)).data;
    const emp102 = (await empSim.getEmployeeDetail(102)).data;
    const activeMap = empSim.getLinkedUserActiveMap();

    assert.equal(u3.is_active, false, "User #3 is inactive");
    assert.equal(emp102.is_active, true, "Employee #102 remains independently active per backend");
    assert.equal(activeMap[3], false, "Linked user map reports User #3 as inactive");
    assert.equal(activeMap[1], true, "Active User #1 reported as true");
  });

  // ==========================================================================
  // Cross-Workflow Invariant: 3G.3C Own-Role 403 Protection Preserved
  // ==========================================================================

  await runTest("XW-1", "3G.3C Frontend-only own-role modification safeguard remains enforced on shared roleStore", async () => {
    const { roleStore, roleSim, actor } = createIsolatedHarness(0);
    const adminRole = roleStore.getRoleByCode("ADMIN");
    await expectApiError(
      roleSim.updateRolePermissions(
        adminRole.id,
        { permission_codes: adminRole.permissions },
        actor()
      ),
      403,
      "Actor #1 (ADMIN) modifying ADMIN role permissions"
    );
  });

  // ==========================================================================
  // Static UI / Architecture / Governance Verification (F-03, F-05, F-07, F-08)
  // ==========================================================================

  await runTest("STATIC-1", "F-03/F-05/F-07/F-08 UI & architecture consistency checks across Admin pages", async () => {
    const read = (rel) => fs.readFileSync(path.join(repoRoot, rel), "utf8");

    const sharedSrc = read("frontend/src/features/admin/components/AdminShared.tsx");
    const overviewSrc = read("frontend/src/features/admin/AdminPage.tsx");
    const auditSrc = read("frontend/src/features/admin/pages/AdminAuditLogsPage.tsx");
    const usersSrc = read("frontend/src/features/admin/pages/AdminUsersPage.tsx");
    const empsSrc = read("frontend/src/features/admin/pages/AdminEmployeesPage.tsx");
    const rolesSrc = read("frontend/src/features/admin/pages/AdminRolesPermissionsPage.tsx");
    const roleStoreSrc = read("frontend/src/features/admin/simulation/adminSimulationRoleStore.ts");
    const coordSrc = read("frontend/src/features/admin/simulation/adminSimulationCoordinator.ts");

    // F-08: AdminSimulationBanner generalized (zero hardcoded Phase 3G.3A) & reused in all 3 pages
    assert.ok(
      !sharedSrc.includes("Phase 3G.3A"),
      "AdminShared.tsx must not hardcode Phase 3G.3A in AdminSimulationBanner"
    );
    assert.ok(usersSrc.includes("<AdminSimulationBanner"), "AdminUsersPage uses AdminSimulationBanner");
    assert.ok(empsSrc.includes("<AdminSimulationBanner"), "AdminEmployeesPage uses AdminSimulationBanner");
    assert.ok(rolesSrc.includes("<AdminSimulationBanner"), "AdminRolesPermissionsPage uses AdminSimulationBanner");

    // F-03: Unified resetAllAdminSimulations wired in all 3 simulation pages; single-role revert preserved
    assert.ok(usersSrc.includes("resetAllAdminSimulations()"), "AdminUsersPage calls resetAllAdminSimulations");
    assert.ok(empsSrc.includes("resetAllAdminSimulations()"), "AdminEmployeesPage calls resetAllAdminSimulations");
    assert.ok(rolesSrc.includes("resetAllAdminSimulations()"), "AdminRolesPermissionsPage calls resetAllAdminSimulations");
    assert.ok(
      rolesSrc.includes("adminRolePermissionSimulation.resetRolePermissions("),
      "AdminRolesPermissionsPage preserves single-role revert"
    );

    // F-05: Clear separation of Live Server (Read-Only GET) vs Offline Simulation (Zero silent fallback)
    assert.ok(overviewSrc.includes("Live Server"), "AdminPage explicitly labels Live Server");
    assert.ok(auditSrc.includes("Live Server"), "AdminAuditLogsPage explicitly labels Live Server");
    assert.ok(
      !overviewSrc.includes("simulation/"),
      "AdminPage must never silently import or fall back to simulation fixtures"
    );
    assert.ok(
      !auditSrc.includes("simulation/"),
      "AdminAuditLogsPage must never silently import or fall back to simulation fixtures"
    );
    for (const [label, src] of [
      ["AdminUsersPage", usersSrc],
      ["AdminEmployeesPage", empsSrc],
      ["AdminRolesPermissionsPage", rolesSrc],
    ]) {
      assert.ok(!src.includes("adminService"), `${label} must not import adminService`);
      assert.ok(!src.includes("apiRequest"), `${label} must not import apiRequest`);
      assert.ok(
        src.includes("SIMULATION MODE — CHANGES ARE NOT SAVED TO SERVER"),
        `${label} must show verbatim simulation banner title`
      );
    }

    // F-07: Linked User inactive indicator in Employees table + Drawer, and actor refresh in catch blocks
    assert.ok(empsSrc.includes("getLinkedUserActiveMap"), "AdminEmployeesPage uses getLinkedUserActiveMap");
    assert.ok(empsSrc.includes("User ngừng kích hoạt"), "AdminEmployeesPage shows inactive User badge");
    assert.ok(
      empsSrc.includes("Trạng thái tài khoản User liên kết"),
      "AdminEmployeesPage Drawer displays linked User status separately from Employee.is_active"
    );
    const userCatchActorMatches =
      usersSrc.match(/catch \(err: unknown\) \{[\s\S]{0,240}setSimulationActor\(/g) ?? [];
    assert.ok(
      userCatchActorMatches.length >= 4,
      `AdminUsersPage must refresh simulationActor in all 4 mutation catch blocks (found ${userCatchActorMatches.length})`
    );
    const empCatchActorMatches =
      empsSrc.match(/catch \(err: unknown\) \{[\s\S]{0,240}setSimulationActor\(/g) ?? [];
    assert.ok(
      empCatchActorMatches.length >= 2,
      `AdminEmployeesPage must refresh simulationActor in both mutation catch blocks (found ${empCatchActorMatches.length})`
    );
    const roleCatchActorMatches =
      rolesSrc.match(/catch \(err: unknown\) \{[\s\S]{0,240}setSimulationActor\(/g) ?? [];
    assert.ok(
      roleCatchActorMatches.length >= 1,
      `AdminRolesPermissionsPage must refresh simulationActor in mutation catch block (found ${roleCatchActorMatches.length})`
    );

    // Acyclic DAG check: roleStore must NOT import any simulator or coordinator
    assert.ok(
      !/^import\s+.*adminUserLifecycleSimulation/m.test(roleStoreSrc),
      "roleStore must not import adminUserLifecycleSimulation"
    );
    assert.ok(
      !/^import\s+.*adminEmployeeSimulation/m.test(roleStoreSrc),
      "roleStore must not import adminEmployeeSimulation"
    );
    assert.ok(
      !/^import\s+.*adminRolePermissionSimulation/m.test(roleStoreSrc),
      "roleStore must not import adminRolePermissionSimulation"
    );
    assert.ok(
      !/^import\s+.*adminSimulationCoordinator/m.test(roleStoreSrc),
      "roleStore must not import adminSimulationCoordinator"
    );
    assert.ok(coordSrc.includes("resetAllAdminSimulations"));
  });

  await runTest("STATIC-2", "Static security hygiene scan across all new and modified Admin remediation files", async () => {
    const files = [
      "frontend/src/features/admin/simulation/adminSimulationRoleStore.ts",
      "frontend/src/features/admin/simulation/adminSimulationCoordinator.ts",
      "frontend/src/features/admin/simulation/adminUserLifecycleSimulation.ts",
      "frontend/src/features/admin/simulation/adminEmployeeSimulation.ts",
      "frontend/src/features/admin/simulation/adminRolePermissionSimulation.ts",
      "frontend/src/features/admin/components/AdminShared.tsx",
      "frontend/src/features/admin/AdminPage.tsx",
      "frontend/src/features/admin/pages/AdminAuditLogsPage.tsx",
      "frontend/src/features/admin/pages/AdminUsersPage.tsx",
      "frontend/src/features/admin/pages/AdminEmployeesPage.tsx",
      "frontend/src/features/admin/pages/AdminRolesPermissionsPage.tsx",
    ];
    const forbiddenPatterns = [
      { name: "password_hash", re: /\bpassword_hash\b/ },
      { name: "localStorage", re: /\blocalStorage\b/ },
      { name: "sessionStorage", re: /\bsessionStorage\b/ },
      { name: "document.cookie", re: /document\.cookie/ },
      { name: "console.*", re: /\bconsole\.(log|warn|error|info|debug)\b/ },
      { name: "dangerouslySetInnerHTML", re: /dangerouslySetInnerHTML/ },
      { name: "explicit any", re: /:\s*any\b|\bas\s+any\b/ },
      { name: "direct fetch/axios", re: /\b(fetch|axios)\s*\(/ },
      { name: "HTTP write method", re: /method\s*:\s*["'](POST|PUT|PATCH|DELETE)["']/ },
    ];
    for (const rel of files) {
      const content = fs.readFileSync(path.join(repoRoot, rel), "utf8");
      for (const pat of forbiddenPatterns) {
        assert.ok(
          !pat.re.test(content),
          `Security hygiene violation in ${rel}: matched ${pat.name}`
        );
      }
    }
  });

  // ==========================================================================
  // Reset / Pending Mutation Race Remediation (Deterministic Barrier Groups A–F)
  // ==========================================================================

  function createMutationBarrier() {
    const waiters = [];
    let arrivedCount = 0;
    let arrivalResolvers = [];

    const waitForMutationLatency = () =>
      new Promise((resolve) => {
        arrivedCount += 1;
        for (const fn of arrivalResolvers.splice(0)) fn();
        waiters.push(resolve);
      });

    async function waitUntilArrived(expectedCount = 1) {
      while (arrivedCount < expectedCount) {
        await new Promise((r) => arrivalResolvers.push(r));
      }
    }

    function releaseNext() {
      const fn = waiters.shift();
      if (fn) fn();
    }

    function releaseAll() {
      while (waiters.length > 0) {
        waiters.shift()();
      }
    }

    return {
      waitForMutationLatency,
      waitUntilArrived,
      releaseNext,
      releaseAll,
      getArrivedCount: () => arrivedCount,
    };
  }

  function createBarrierHarness(waitOverrides = {}) {
    const userBarrier = createMutationBarrier();
    const empBarrier = createMutationBarrier();
    const roleBarrier = createMutationBarrier();

    let userUseBarrier = true;
    let empUseBarrier = true;
    let roleUseBarrier = true;

    const roleStore = mod.createAdminSimulationRoleStore();
    const userSim = mod.createAdminUserLifecycleSimulator({
      simulatedLatencyMs: 0,
      roleStore,
      waitForMutationLatency:
        waitOverrides.userWait ??
        ((ms) => (userUseBarrier ? userBarrier.waitForMutationLatency(ms) : Promise.resolve())),
    });
    const empSim = mod.createAdminEmployeeSimulator({
      simulatedLatencyMs: 0,
      userSimulator: userSim,
      waitForMutationLatency:
        waitOverrides.empWait ??
        ((ms) => (empUseBarrier ? empBarrier.waitForMutationLatency(ms) : Promise.resolve())),
    });
    const roleSim = mod.createAdminRolePermissionSimulator({
      simulatedLatencyMs: 0,
      roleStore,
      userSimulator: userSim,
      waitForMutationLatency:
        waitOverrides.roleWait ??
        ((ms) => (roleUseBarrier ? roleBarrier.waitForMutationLatency(ms) : Promise.resolve())),
    });
    const coordinator = mod.createAdminSimulationCoordinator({
      roleStore,
      userSim,
      empSim,
      roleSim,
    });
    const actor = () => userSim.getCurrentSimulationActor(true);
    return {
      roleStore,
      userSim,
      empSim,
      roleSim,
      coordinator,
      actor,
      userBarrier,
      empBarrier,
      roleBarrier,
      setUseBarrier: ({ user, emp, role }) => {
        if (typeof user === "boolean") userUseBarrier = user;
        if (typeof emp === "boolean") empUseBarrier = emp;
        if (typeof role === "boolean") roleUseBarrier = role;
      },
    };
  }

  async function expectResetCancelled(promise, label) {
    let caught = null;
    try {
      await promise;
    } catch (err) {
      caught = err;
    }
    assert.ok(caught, `${label}: expected reset cancellation (ABORTED), but mutation succeeded`);
    assert.equal(
      caught.code,
      "ABORTED",
      `${label}: expected code ABORTED (not 403/409/422), got ${caught.code} (status=${caught.status})`
    );
    assert.equal(caught.isAborted, true, `${label}: expected isAborted === true`);
    assert.equal(caught.status, 0, `${label}: expected status === 0`);
    return caught;
  }

  function assertPristineCanonicalState({ roleStore, userSim, empSim }, label) {
    const baselineUsers = mod.createInitialSyntheticAdminUsers();
    const baselineEmps = mod.createInitialSyntheticAdminEmployees();
    const initialRoles = roleStore.getInitialRoles();

    const users = userSim.getSnapshot();
    const emps = empSim.getSnapshot();
    const roles = roleStore.getRoles();

    assert.equal(users.length, baselineUsers.length, `${label}: user count must match pristine baseline`);
    assert.equal(emps.length, baselineEmps.length, `${label}: employee count must match pristine baseline`);
    assert.equal(roles.length, 4, `${label}: canonical role count must be 4`);

    for (const baseU of baselineUsers) {
      const actualU = users.find((u) => u.id === baseU.id);
      assert.ok(actualU, `${label}: baseline user #${baseU.id} must exist`);
      assert.equal(actualU.email, baseU.email, `${label}: user #${baseU.id} email pristine`);
      assert.equal(actualU.full_name, baseU.full_name, `${label}: user #${baseU.id} full_name pristine`);
      assert.equal(actualU.phone, baseU.phone, `${label}: user #${baseU.id} phone pristine`);
      assert.equal(actualU.role_code, baseU.role_code, `${label}: user #${baseU.id} role_code pristine`);
      assert.equal(actualU.is_active, baseU.is_active, `${label}: user #${baseU.id} is_active pristine`);
      assert.equal(actualU.is_locked, baseU.is_locked, `${label}: user #${baseU.id} is_locked pristine`);
      assert.equal(actualU.employee_id, baseU.employee_id, `${label}: user #${baseU.id} employee_id pristine`);
      assert.equal(actualU.employee_code, baseU.employee_code, `${label}: user #${baseU.id} employee_code pristine`);
      const roleBase = initialRoles.find((r) => r.code === baseU.role_code);
      assert.deepEqual(actualU.permissions, roleBase.permissions, `${label}: user #${baseU.id} permissions canonical`);
    }

    for (const baseE of baselineEmps) {
      const actualE = emps.find((e) => e.id === baseE.id);
      assert.ok(actualE, `${label}: baseline employee #${baseE.id} must exist`);
      assert.equal(actualE.user_id, baseE.user_id, `${label}: employee #${baseE.id} user_id pristine`);
      assert.equal(actualE.employee_code, baseE.employee_code, `${label}: employee #${baseE.id} code pristine`);
      assert.equal(actualE.full_name, baseE.full_name, `${label}: employee #${baseE.id} full_name pristine`);
      assert.equal(actualE.phone, baseE.phone, `${label}: employee #${baseE.id} phone pristine`);
      assert.equal(actualE.department, baseE.department, `${label}: employee #${baseE.id} department pristine`);
      assert.equal(actualE.job_title, baseE.job_title, `${label}: employee #${baseE.id} job_title pristine`);
      assert.equal(actualE.max_active_leads, baseE.max_active_leads, `${label}: employee #${baseE.id} max_active_leads pristine`);
      assert.equal(actualE.is_available, baseE.is_available, `${label}: employee #${baseE.id} is_available pristine`);
      assert.equal(actualE.is_active, baseE.is_active, `${label}: employee #${baseE.id} is_active pristine`);
      const linkedU = users.find((u) => u.id === actualE.user_id);
      assert.ok(linkedU && linkedU.employee_id === actualE.id, `${label}: bidirectional 1:1 link intact`);
    }

    for (const r of roles) {
      const baseR = initialRoles.find((b) => b.id === r.id);
      assert.deepEqual(r.permissions, baseR.permissions, `${label}: role ${r.code} canonical permissions`);
    }
  }

  // Group A — User Lifecycle pending reset (all 7 mutations)
  await runTest("RST-A1", "Pending User.createUser is cancelled (ABORTED) after resetAllAdminSimulations with pristine state", async () => {
    const h = createBarrierHarness();
    const pending = h.userSim.createUser(
      {
        email: "stale.create@mip-sim.example.invalid",
        password: "SimTestPassword#2026",
        full_name: "Synthetic Stale Create",
        phone: "+84-000-000-601",
        role_code: "SALES_STAFF",
        is_active: true,
      },
      h.actor()
    );
    await h.userBarrier.waitUntilArrived(1);
    h.coordinator.resetAllAdminSimulations();
    h.userBarrier.releaseAll();
    await expectResetCancelled(pending, "RST-A1 createUser");
    assertPristineCanonicalState(h, "RST-A1");
  });

  await runTest("RST-A2", "Pending User.updateUser is cancelled (ABORTED) after resetAllAdminSimulations (zero User overwrite & zero Employee cascade)", async () => {
    const h = createBarrierHarness();
    const pending = h.userSim.updateUser(
      3,
      { full_name: "Synthetic Stale Overwrite", phone: "+84-000-000-602" },
      h.actor()
    );
    await h.userBarrier.waitUntilArrived(1);
    h.coordinator.resetAllAdminSimulations();
    h.userBarrier.releaseAll();
    await expectResetCancelled(pending, "RST-A2 updateUser");
    assertPristineCanonicalState(h, "RST-A2");
  });

  await runTest("RST-A3", "Pending User.changeUserRole is cancelled (ABORTED) after resetAllAdminSimulations with pristine state", async () => {
    const h = createBarrierHarness();
    const pending = h.userSim.changeUserRole(4, { role_code: "MARKETING_ANALYST" }, h.actor());
    await h.userBarrier.waitUntilArrived(1);
    h.coordinator.resetAllAdminSimulations();
    h.userBarrier.releaseAll();
    await expectResetCancelled(pending, "RST-A3 changeUserRole");
    assertPristineCanonicalState(h, "RST-A3");
  });

  await runTest("RST-A4", "Pending User.activateUser is cancelled (ABORTED) after resetAllAdminSimulations with pristine state", async () => {
    const h = createBarrierHarness();
    h.setUseBarrier({ user: false });
    await h.userSim.deactivateUser(4, h.actor());
    h.setUseBarrier({ user: true });

    const pending = h.userSim.activateUser(4, h.actor());
    await h.userBarrier.waitUntilArrived(1);
    h.coordinator.resetAllAdminSimulations();
    h.userBarrier.releaseAll();
    await expectResetCancelled(pending, "RST-A4 activateUser");
    assertPristineCanonicalState(h, "RST-A4");
  });

  await runTest("RST-A5", "Pending User.deactivateUser is cancelled (ABORTED) after resetAllAdminSimulations with pristine state", async () => {
    const h = createBarrierHarness();
    const pending = h.userSim.deactivateUser(3, h.actor());
    await h.userBarrier.waitUntilArrived(1);
    h.coordinator.resetAllAdminSimulations();
    h.userBarrier.releaseAll();
    await expectResetCancelled(pending, "RST-A5 deactivateUser");
    assertPristineCanonicalState(h, "RST-A5");
  });

  await runTest("RST-A6", "Pending User.unlockUser is cancelled (ABORTED) after resetAllAdminSimulations (User #5 stays locked baseline)", async () => {
    const h = createBarrierHarness();
    const pending = h.userSim.unlockUser(5, h.actor());
    await h.userBarrier.waitUntilArrived(1);
    h.coordinator.resetAllAdminSimulations();
    h.userBarrier.releaseAll();
    await expectResetCancelled(pending, "RST-A6 unlockUser");
    assertPristineCanonicalState(h, "RST-A6");
  });

  await runTest("RST-A7", "Pending User.resetUserPassword is cancelled (ABORTED) after resetAllAdminSimulations (User #5 stays locked baseline)", async () => {
    const h = createBarrierHarness();
    const pending = h.userSim.resetUserPassword(
      5,
      { new_password: "SimResetPassword#2026" },
      h.actor()
    );
    await h.userBarrier.waitUntilArrived(1);
    h.coordinator.resetAllAdminSimulations();
    h.userBarrier.releaseAll();
    await expectResetCancelled(pending, "RST-A7 resetUserPassword");
    assertPristineCanonicalState(h, "RST-A7");
  });

  // Group B — Employee pending reset (both 2 mutations)
  await runTest("RST-B1", "Pending Employee.createEmployee is cancelled (ABORTED) after resetAllAdminSimulations with zero orphan/dangling links", async () => {
    const h = createBarrierHarness();
    const pending = h.empSim.createEmployee(
      {
        user_id: 2,
        employee_code: "SIM_EMP_777",
        full_name: "Synthetic Stale Employee",
        department: "Operations",
        job_title: "Specialist",
        phone: "+84-000-000-777",
        max_active_leads: 15,
        is_available: true,
      },
      h.actor()
    );
    await h.empBarrier.waitUntilArrived(1);
    h.coordinator.resetAllAdminSimulations();
    h.empBarrier.releaseAll();
    await expectResetCancelled(pending, "RST-B1 createEmployee");
    assertPristineCanonicalState(h, "RST-B1");
  });

  await runTest("RST-B2", "Pending Employee.updateEmployee is cancelled (ABORTED) after resetAllAdminSimulations with pristine state", async () => {
    const h = createBarrierHarness();
    const pending = h.empSim.updateEmployee(
      102,
      { department: "Stale Dept Overwrite", max_active_leads: 99 },
      h.actor()
    );
    await h.empBarrier.waitUntilArrived(1);
    h.coordinator.resetAllAdminSimulations();
    h.empBarrier.releaseAll();
    await expectResetCancelled(pending, "RST-B2 updateEmployee");
    assertPristineCanonicalState(h, "RST-B2");
  });

  // Group C — Role-Permission pending reset
  await runTest("RST-C1", "Pending Role.updateRolePermissions is cancelled (ABORTED) after resetAllAdminSimulations with canonical 4 roles / 27 permissions", async () => {
    const h = createBarrierHarness();
    const staffRole = h.roleStore.getRoleByCode("SALES_STAFF");
    const pending = h.roleSim.updateRolePermissions(
      staffRole.id,
      { permission_codes: [...staffRole.permissions, "analytics:campaign:read"] },
      h.actor()
    );
    await h.roleBarrier.waitUntilArrived(1);
    h.coordinator.resetAllAdminSimulations();
    h.roleBarrier.releaseAll();
    await expectResetCancelled(pending, "RST-C1 updateRolePermissions");
    assertPristineCanonicalState(h, "RST-C1");
  });

  // Group D — Single-role revert race (role-scoped generation invalidation)
  await runTest("RST-D1", "Single-role resetRolePermissions(roleId) cancels pending update for that role while preserving concurrent update for an unrelated role", async () => {
    const h = createBarrierHarness();
    const smRole = h.roleStore.getRoleByCode("SALES_MANAGER");
    const staffRole = h.roleStore.getRoleByCode("SALES_STAFF");

    const smPending = h.roleSim.updateRolePermissions(
      smRole.id,
      { permission_codes: [...smRole.permissions, "iam:employee:manage"] },
      h.actor()
    );
    const staffPending = h.roleSim.updateRolePermissions(
      staffRole.id,
      { permission_codes: [...staffRole.permissions, "analytics:campaign:read"] },
      h.actor()
    );

    await h.roleBarrier.waitUntilArrived(2);

    // Revert ONLY SALES_MANAGER while both updates are paused mid-flight
    h.roleSim.resetRolePermissions(smRole.id);
    h.roleBarrier.releaseAll();

    // SALES_MANAGER update must be cancelled and remain canonical
    await expectResetCancelled(smPending, "RST-D1 SALES_MANAGER update");
    const smAfter = h.roleStore.getRoleByCode("SALES_MANAGER");
    assert.ok(
      !smAfter.permissions.includes("iam:employee:manage"),
      "SALES_MANAGER must stay canonical after single-role revert"
    );

    // SALES_STAFF update (unrelated role) must SUCCEED cleanly!
    const staffRes = await staffPending;
    assert.ok(
      staffRes.data.permissions.includes("analytics:campaign:read"),
      "Unrelated SALES_STAFF update must not be cancelled by SALES_MANAGER single-role revert"
    );
    assert.ok(
      h.userSim.getSnapshot().find((u) => u.id === 4).permissions.includes("analytics:campaign:read"),
      "Unrelated SALES_STAFF permission update propagates to User #4"
    );
  });

  // Group E — Post-reset new mutation & Single-flight lock ownership safety
  await runTest("RST-E1", "Lock ownership: stale pre-reset User/Employee operation finishing late does NOT delete new post-reset operation's lock", async () => {
    const staleUserBarrier = createMutationBarrier();
    const freshUserBarrier = createMutationBarrier();
    let userCallIdx = 0;

    const staleEmpBarrier = createMutationBarrier();
    const freshEmpBarrier = createMutationBarrier();
    let empCallIdx = 0;

    const h = createBarrierHarness({
      userWait: () => {
        userCallIdx += 1;
        return userCallIdx === 1
          ? staleUserBarrier.waitForMutationLatency()
          : freshUserBarrier.waitForMutationLatency();
      },
      empWait: () => {
        empCallIdx += 1;
        return empCallIdx === 1
          ? staleEmpBarrier.waitForMutationLatency()
          : freshEmpBarrier.waitForMutationLatency();
      },
    });

    // 1. User lock ownership test (lockKey: update-user:3)
    const staleUserOp = h.userSim.updateUser(3, { full_name: "Synthetic Stale User A" }, h.actor());
    await staleUserBarrier.waitUntilArrived(1);

    h.coordinator.resetAllAdminSimulations();

    // Start new post-reset mutation B with the EXACT same lockKey
    const freshUserOp = h.userSim.updateUser(3, { full_name: "Synthetic Fresh User B" }, h.actor());
    await freshUserBarrier.waitUntilArrived(1);

    // Release stale A FIRST so its finally runs while fresh B is STILL pending
    staleUserBarrier.releaseAll();
    await expectResetCancelled(staleUserOp, "RST-E1 staleUserOp");

    // Attempt duplicate C on update-user:3 while fresh B is still pending -> MUST reject 409 CONFLICT!
    await expectApiError(
      h.userSim.updateUser(3, { full_name: "Synthetic Duplicate User C" }, h.actor()),
      409,
      "RST-E1 duplicate user C must still be blocked by fresh B's lock"
    );

    // Now release fresh B -> succeeds and persists cleanly (and cascades to Employee #102!)
    freshUserBarrier.releaseAll();
    const freshUserRes = await freshUserOp;
    assert.equal(freshUserRes.data.full_name, "Synthetic Fresh User B");
    assert.equal(h.empSim.getSnapshot().find((e) => e.id === 102).full_name, "Synthetic Fresh User B");

    // 2. Employee lock ownership test (lockKey: update-employee:102)
    const staleEmpOp = h.empSim.updateEmployee(102, { department: "Stale Emp A" }, h.actor());
    await staleEmpBarrier.waitUntilArrived(1);

    h.coordinator.resetAllAdminSimulations();

    const freshEmpOp = h.empSim.updateEmployee(102, { department: "Fresh Emp B" }, h.actor());
    await freshEmpBarrier.waitUntilArrived(1);

    staleEmpBarrier.releaseAll();
    await expectResetCancelled(staleEmpOp, "RST-E1 staleEmpOp");

    await expectApiError(
      h.empSim.updateEmployee(102, { department: "Duplicate Emp C" }, h.actor()),
      409,
      "RST-E1 duplicate emp C must still be blocked by fresh B's lock"
    );

    freshEmpBarrier.releaseAll();
    const freshEmpRes = await freshEmpOp;
    assert.equal(freshEmpRes.data.department, "Fresh Emp B");
  });

  await runTest("RST-E2", "Lock ownership: stale pre-reset Role-Permission operation finishing late does NOT delete new post-reset Role lock", async () => {
    const staleRoleBarrier = createMutationBarrier();
    const freshRoleBarrier = createMutationBarrier();
    let roleCallIdx = 0;

    const h = createBarrierHarness({
      roleWait: () => {
        roleCallIdx += 1;
        return roleCallIdx === 1
          ? staleRoleBarrier.waitForMutationLatency()
          : freshRoleBarrier.waitForMutationLatency();
      },
    });

    const staffRole = h.roleStore.getRoleByCode("SALES_STAFF");
    const staleRoleOp = h.roleSim.updateRolePermissions(
      staffRole.id,
      { permission_codes: [...staffRole.permissions, "analytics:campaign:read"] },
      h.actor()
    );
    await staleRoleBarrier.waitUntilArrived(1);

    // Reset via single-role revert (releases update-role-perms:<id> and bumps role generation)
    h.roleSim.resetRolePermissions(staffRole.id);

    const freshRoleOp = h.roleSim.updateRolePermissions(
      staffRole.id,
      { permission_codes: [...staffRole.permissions, "analytics:funnel:read_anonymous"] },
      h.actor()
    );
    await freshRoleBarrier.waitUntilArrived(1);

    // Release stale A while fresh B is still pending
    staleRoleBarrier.releaseAll();
    await expectResetCancelled(staleRoleOp, "RST-E2 staleRoleOp");

    // Duplicate C on same roleId MUST still be blocked with 409 CONFLICT
    await expectApiError(
      h.roleSim.updateRolePermissions(
        staffRole.id,
        { permission_codes: [...staffRole.permissions, "analytics:campaign:read"] },
        h.actor()
      ),
      409,
      "RST-E2 duplicate role C must be blocked by fresh B's lock"
    );

    freshRoleBarrier.releaseAll();
    const freshRoleRes = await freshRoleOp;
    assert.ok(freshRoleRes.data.permissions.includes("analytics:funnel:read_anonymous"));
    assert.ok(!freshRoleRes.data.permissions.includes("analytics:campaign:read"));
  });

  // Group F — Repeated concurrent reset across all 3 simulators simultaneously
  await runTest("RST-F1", "Repeated resetAllAdminSimulations invalidates concurrent pending mutations across all 3 simulators and allows clean post-reset mutations", async () => {
    const h = createBarrierHarness();
    const staffRole = h.roleStore.getRoleByCode("SALES_STAFF");

    const pUser = h.userSim.updateUser(3, { full_name: "Synthetic Concurrent Stale User" }, h.actor());
    const pEmp = h.empSim.createEmployee(
      {
        user_id: 2,
        employee_code: "SIM_EMP_999",
        full_name: "Synthetic Concurrent Stale Emp",
        department: "Sales",
        job_title: "Rep",
        phone: null,
        max_active_leads: 10,
        is_available: true,
      },
      h.actor()
    );
    const pRole = h.roleSim.updateRolePermissions(
      staffRole.id,
      { permission_codes: [...staffRole.permissions, "analytics:campaign:read"] },
      h.actor()
    );

    await Promise.all([
      h.userBarrier.waitUntilArrived(1),
      h.empBarrier.waitUntilArrived(1),
      h.roleBarrier.waitUntilArrived(1),
    ]);

    // Trigger repeated back-to-back resets
    h.coordinator.resetAllAdminSimulations();
    h.coordinator.resetAllAdminSimulations();
    h.coordinator.resetAllAdminSimulations();

    // Release all three stale barriers
    h.userBarrier.releaseAll();
    h.empBarrier.releaseAll();
    h.roleBarrier.releaseAll();

    await expectResetCancelled(pUser, "RST-F1 stale user");
    await expectResetCancelled(pEmp, "RST-F1 stale employee");
    await expectResetCancelled(pRole, "RST-F1 stale role");
    assertPristineCanonicalState(h, "RST-F1 after repeated resets");

    // Verify fresh mutations work cleanly across all 3 simulators after reset
    h.setUseBarrier({ user: false, emp: false, role: false });
    const postUser = await h.userSim.updateUser(
      3,
      { full_name: "Synthetic Post Reset Valid" },
      h.actor()
    );
    assert.equal(postUser.data.full_name, "Synthetic Post Reset Valid");
    assert.equal(h.empSim.getSnapshot().find((e) => e.id === 102).full_name, "Synthetic Post Reset Valid");

    const postEmp = await h.empSim.updateEmployee(102, { max_active_leads: 45 }, h.actor());
    assert.equal(postEmp.data.max_active_leads, 45);

    const postRole = await h.roleSim.updateRolePermissions(
      staffRole.id,
      { permission_codes: [...staffRole.permissions, "analytics:campaign:read"] },
      h.actor()
    );
    assert.ok(postRole.data.permissions.includes("analytics:campaign:read"));
  });

  // Clean up singleton state back to pristine baseline and assert ZERO real network calls
  mod.resetAllAdminSimulations();
  assert.equal(networkFetchCalls, 0, `Expected 0 real network fetch calls, got ${networkFetchCalls}`);

  const failed = results.filter((r) => !r.pass);
  console.log(`\n=== PHASE 3G.3D CROSS-WORKFLOW REMEDIATION SUMMARY ===`);
  console.log(
    `Total test cases: ${results.length} | Passed: ${results.length - failed.length} | Failed: ${failed.length}`
  );
  console.log(`Network fetch calls intercepted: ${networkFetchCalls}`);

  if (failed.length > 0) {
    exitCode = 1;
  }
} finally {
  fs.rmSync(tmpDir, { recursive: true, force: true });
}

if (exitCode !== 0) {
  process.exit(exitCode);
}
