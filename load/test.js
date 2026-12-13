import http from "k6/http";
import { check } from "k6";
export const options = { stages: [
  { duration: "1m", target: 50 }, { duration: "3m", target: 200 }, { duration: "1m", target: 0 } ] };
export default function () {
  check(http.get(`${__ENV.BASE_URL}/products`), { "200": (r) => r.status === 200 });
}
